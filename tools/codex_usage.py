"""透過本機 Codex App Server 查詢帳號與用量，不執行模型推論。"""

import asyncio
import datetime
import json
from pathlib import Path
import re
import shutil
import sys
import time

TIMEOUT_SECONDS = 25
UPDATE_INTERVAL_SECONDS = 60  # 額度查詢間隔，可依需要調整。
STATUS_INTERVAL_SECONDS = 10  # 工作階段查詢間隔。
STATUS_THREAD_LIMIT = 20  # 只檢查最近的工作階段。
STATUS_RECENT_SECONDS = 120  # 最近活動僅用於顯示「可能工作中」。
RECONNECT_DELAY_SECONDS = 10


class CodexError(Exception):
    pass


class DisplayState:
    # 建立預覽畫面需要的資料，初始狀態皆為未知或無資料。
    def __init__(self):
        self.status = "未知"
        self.task_count = None
        self.count_partial = False
        self.status_updated = None
        self.short = None
        self.weekly = None
        self.usage_updated = None
        self.usage_available = False
        self.usage_note = None
        self.last_display = None

    # 將目前狀態與額度印成畫面預覽；force 為 True 時即使內容沒變也重印。
    def render(self, force=False):
        # 將上次成功更新時間轉成容易閱讀的文字。
        def stamp(value):
            return value.strftime("%m/%d %H:%M:%S") if value else "尚無資料"

        # 將剩餘額度轉成百分比文字；沒有數值時顯示無資料。
        def percent(value):
            return f"剩餘 {value:g}%" if value is not None else "無資料"

        count = (f"{'至少 ' if self.count_partial else ''}{self.task_count} 個進行中"
            if self.task_count is not None else "未知")
        stale = "（上次資料）" if not self.usage_available and self.usage_updated else ""
        lines = ["        CODEX", 
                    f"狀態    {self.status}", 
                    f"任務    {count}",
                    f"短時段  {percent(self.short)}{stale}", 
                    f"每週    {percent(self.weekly)}{stale}",
                    f"狀態更新 {stamp(self.status_updated)}", 
                    f"額度更新 {stamp(self.usage_updated)}"
        ]
        if self.usage_note:
            lines.append(self.usage_note)
        output = "\n".join(lines)
        signature = (self.status, 
                    self.task_count, 
                    self.count_partial, 
                    self.short, 
                    self.weekly,
                    self.usage_available, 
                    self.usage_note
        )
        if force or signature != self.last_display:
            self.last_display = signature
            print("\n" + output + "\n", flush=True)


# 尋找 Codex 執行檔，先查詢系統 PATH，再查詢 VS Code 擴充套件資料夾。
# 回傳執行檔路徑；都找不到時回傳 None。
def find_codex():
    
    executable = shutil.which("codex")
    if executable:
        return executable
    # VS Code 擴充套件內附的 Codex 不一定會加入系統 PATH。
    extensions = Path.home() / ".vscode" / "extensions"
    candidates = list(extensions.glob("openai.chatgpt-*/bin/windows-x86_64/codex.exe"))
    # 從擴充套件資料夾名稱取出版本號，供挑選最新版本。
    def version(path):
        match = re.search(r"openai\.chatgpt-(\d+)\.(\d+)\.(\d+)", str(path))
        return tuple(map(int, match.groups())) if match else (0, 0, 0)
    return str(max(candidates, key=version)) if candidates else None


class AppServer:
    # 保存 App Server 程序與畫面資料，並啟動背景訊息讀取。
    def __init__(self, process, display):
        self.process = process
        self.display = display
        self.pending = {}
        self.next_id = 0
        self.status_changed = asyncio.Event()
        self.reader = asyncio.create_task(self.read_messages())

    # 持續讀取 App Server 的回覆與通知，將回覆交給對應的請求。
    async def read_messages(self):
        try:
            while line := await self.process.stdout.readline():
                try:
                    message = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if message.get("method") == "thread/status/changed":
                    # 通知僅涵蓋這條連線可見的對話，不能單獨代表整體狀態。
                    self.status_changed.set()
                elif "id" in message and message["id"] in self.pending:
                    future = self.pending.pop(message["id"])
                    if not future.done():
                        future.set_result(message)
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(CodexError("Codex App Server 已結束。"))
            self.pending.clear()

    # 傳送指定方法與參數給 App Server，等待並回傳查詢結果。
    async def request(self, method, params):
        self.next_id += 1
        request_id = self.next_id
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = future
        try:
            message = {"id": request_id, "method": method, "params": params}
            self.process.stdin.write((json.dumps(message) + "\n").encode())
            await self.process.stdin.drain()
            response = await asyncio.wait_for(future, TIMEOUT_SECONDS)
            if "error" in response:
                raise CodexError("查詢失敗，可能是登入失效、網路中斷或此登入方式不支援此資料。")
            return response.get("result") or {}
        finally:
            self.pending.pop(request_id, None)


# 根據工作階段與目前時間判斷狀態，近期活動可能只能作為推測。
# thread 為工作階段資料，now 為目前 Unix 時間；回傳狀態文字。
def classify_thread(thread, now):
    """將可確認狀態與根據近期活動的推測分開。"""
    runtime = thread.get("status") or {}
    kind = runtime.get("type")
    flags = runtime.get("activeFlags") or []
    if kind == "active":
        if any(flag in flags for flag in ("waitingOnApproval", "waitingOnUserInput")):
            return "等待處理"
        return "工作中"
    turns = thread.get("turns") or []
    latest = turns[-1] if turns and isinstance(turns[-1], dict) else {}
    turn_status = latest.get("status")
    if turn_status in ("inProgress", "running", "active"):
        return "工作中"
    if kind == "notLoaded" and turn_status == "interrupted":
        recency = thread.get("recencyAt")
        if isinstance(recency, (int, float)) and 0 <= now - recency < STATUS_RECENT_SECONDS:
            return "可能工作中"
        return "未知"
    if turn_status in ("completed", "failed", "cancelled", "canceled"):
        return "已結束"
    if kind == "idle":
        return "閒置"
    return "未知"


# 查詢最近的工作階段並整理任務數量，更新預覽中的整體狀態。
async def show_work_status(server):
    # 最近工作階段僅涵蓋本機可讀的資料，不能視為所有任務的完整清單。
    try:
        result = await server.request(
            "thread/list", {
            "limit": STATUS_THREAD_LIMIT, 
            "sortKey": 
            "recency_at", 
            "sortDirection": 
            "desc",
            "sourceKinds": ["cli", "vscode", "exec", "appServer", "unknown"],
            "archived": False,
        })
        threads = result.get("data")
        if not isinstance(threads, list):
            raise CodexError("無法讀取工作階段清單。")
        semaphore = asyncio.Semaphore(4)
        # 讀取單一工作階段的詳細資料，失敗時回傳未知。
        async def read_thread(item):
            if not isinstance(item, dict) or not item.get("id"):
                return "未知"
            async with semaphore:
                try:
                    result = await asyncio.wait_for(server.request("thread/read", {
                        "threadId": item["id"], "includeTurns": True,
                    }), timeout=8)
                    thread = result.get("thread")
                    return classify_thread(thread, time.time()) if isinstance(thread, dict) else "未知"
                except (CodexError, asyncio.TimeoutError, OSError):
                    return "未知"

        statuses = await asyncio.gather(*(read_thread(item) for item in threads))
        count = statuses.count("工作中") + statuses.count("可能工作中")
        incomplete = "未知" in statuses or bool(result.get("nextCursor"))
        display = server.display
        display.status_updated = datetime.datetime.now().astimezone()
        if "等待處理" in statuses:
            display.status = "等待處理"
        elif count:
            display.status = "工作中"
        elif incomplete:
            display.status = "未知"
        else:
            display.status = "已完成"
        # 無法讀取或超出查詢範圍時，任務總數不能視為確定。
        display.task_count = count if count or not incomplete else None
        display.count_partial = incomplete
        display.render()
    except (CodexError, asyncio.TimeoutError, OSError):
        server.display.status = "未知"
        server.display.task_count = None
        server.display.count_partial = False
        server.display.render()


# 將一個額度時段的已使用百分比換算成剩餘百分比；資料無效時回傳 None。
def remaining(window):
    used = window.get("usedPercent") if isinstance(window, dict) else None
    if isinstance(used, (int, float)) and not isinstance(used, bool) and 0 <= used <= 100:
        return 100 - used
    return None


# 查詢登入狀態與額度，成功時更新畫面；失敗時保留上次資料並標示。
async def update_usage(server):
    try:
        result = await server.request("account/read", {"refreshToken": False})
        account = result.get("account")
        if not account:
            raise CodexError("未登入或目前的 App Server 無法取得帳號資訊。請檢查 Codex 登入狀態。")
        mode = account.get("type", "unknown")
        result = await server.request("account/rateLimits/read", {})
        snapshot = result.get("rateLimits") or {}
        display = server.display
        display.short = remaining(snapshot.get("primary"))
        display.weekly = remaining(snapshot.get("secondary"))
        display.usage_updated = datetime.datetime.now().astimezone()
        display.usage_available = True
        display.usage_note = "API 模式，訂閱額度與 API 餘額不同" if mode == "apiKey" else None
        display.render(force=True)
    except (CodexError, asyncio.TimeoutError, OSError) as error:
        server.display.usage_available = False
        server.display.usage_note = f"額度讀取失敗：{error or '查詢逾時'}"
        server.display.render()


# 啟動 App Server、安排狀態與額度更新，連線失敗時等待後重試。
async def main():
    print(f"每 {UPDATE_INTERVAL_SECONDS} 秒查詢用量，每 {STATUS_INTERVAL_SECONDS} 秒查詢工作狀態，按 Ctrl+C 結束。", flush=True)
    display = DisplayState()
    display.render()
    while True:
        process = None
        server = None
        try:
            executable = find_codex()
            if not executable:
                raise CodexError("找不到 Codex，請先安裝並確認 codex 在 PATH 中。")
            process = await asyncio.create_subprocess_exec(
                executable, "app-server", "--listen", "stdio://",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=16 * 1024 * 1024,
            )
            server = AppServer(process, display)
            await server.request("initialize", {"clientInfo": {"name": "codex_usage", "version": "1.0.0"}})
            process.stdin.write(b'{"method":"initialized","params":{}}\n')
            await process.stdin.drain()
            # 定期執行查詢；有通知事件時可提前更新工作狀態。
            async def refresh_loop(callback, interval, event=None):
                while True:
                    if event:
                        event.clear()
                    await callback(server)
                    if event:
                        try:
                            await asyncio.wait_for(event.wait(), interval)
                        except asyncio.TimeoutError:
                            pass
                    else:
                        await asyncio.sleep(interval)

            refreshers = [
                asyncio.create_task(refresh_loop(show_work_status, STATUS_INTERVAL_SECONDS, server.status_changed)),
                asyncio.create_task(refresh_loop(update_usage, UPDATE_INTERVAL_SECONDS)),
            ]
            try:
                done, _ = await asyncio.wait(
                    [*refreshers, server.reader], 
                    return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    task.result()
            finally:
                for task in refreshers:
                    task.cancel()
                await asyncio.gather(*refreshers, return_exceptions=True)
            raise CodexError("Codex App Server 已結束。")
        
        except (CodexError, asyncio.TimeoutError, OSError, ValueError) as error:
            display.status = "未知"
            display.task_count = None
            display.count_partial = False
            display.usage_available = False
            display.usage_note = f"連線失敗：{error or '逾時'}，將重試"
            display.render()

        finally:
            if process is not None:
                if process.returncode is None:
                    process.terminate()
                await process.wait()
            if server is not None:
                await asyncio.gather(server.reader, return_exceptions=True)
                
        await asyncio.sleep(RECONNECT_DELAY_SECONDS)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (CodexError, asyncio.TimeoutError, OSError) as error:
        print(f"無法讀取 Codex 資料：{error or '連線逾時，請稍後再試。'}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n已停止查詢。")
