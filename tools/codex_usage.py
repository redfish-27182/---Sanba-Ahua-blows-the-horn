"""透過本機 Codex App Server 查詢帳號與用量，不執行模型推論。"""

import asyncio
import datetime
import json
from pathlib import Path
import re
import shutil
import sys

TIMEOUT_SECONDS = 25


class CodexError(Exception):
    pass


def find_codex():
    executable = shutil.which("codex")
    if executable:
        return executable
    # VS Code 擴充套件內附的 Codex 不一定會加入系統 PATH。
    extensions = Path.home() / ".vscode" / "extensions"
    candidates = list(extensions.glob("openai.chatgpt-*/bin/windows-x86_64/codex.exe"))
    def version(path):
        match = re.search(r"openai\.chatgpt-(\d+)\.(\d+)\.(\d+)", str(path))
        return tuple(map(int, match.groups())) if match else (0, 0, 0)
    return str(max(candidates, key=version)) if candidates else None


async def request(process, request_id, method, params):
    message = {"id": request_id, "method": method, "params": params}
    process.stdin.write((json.dumps(message) + "\n").encode())
    await process.stdin.drain()
    while True:
        line = await asyncio.wait_for(process.stdout.readline(), TIMEOUT_SECONDS)
        if not line:
            raise CodexError("Codex App Server 已結束，請確認安裝與登入狀態。")
        try:
            response = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue
        if response.get("id") != request_id:
            continue
        if "error" in response:
            raise CodexError("查詢失敗，可能是登入失效、網路中斷或此登入方式不支援此資料。")
        return response.get("result") or {}


def show_window(label, window):
    if not window:
        print(f"{label}：無資料")
        return
    used = window.get("usedPercent")
    minutes = window.get("windowDurationMins")
    reset = window.get("resetsAt")
    period = f"（{minutes} 分鐘）" if minutes is not None else ""
    if isinstance(used, (int, float)) and 0 <= used <= 100:
        print(f"{label}{period}：已使用 {used:g}%，剩餘 {100 - used:g}%")
    else:
        print(f"{label}{period}：用量無資料")
    try:
        value = datetime.datetime.fromtimestamp(reset).astimezone() if reset is not None else None
        print("  重置時間：", value.strftime("%Y-%m-%d %H:%M:%S %Z") if value else "無資料")
    except (ValueError, TypeError, OSError, OverflowError):
        print("  重置時間：無法解析")


async def main():
    executable = find_codex()
    if not executable:
        raise CodexError("找不到 Codex，請先安裝並確認 codex 在 PATH 中。")
    process = await asyncio.create_subprocess_exec(
        executable, "app-server", "--listen", "stdio://",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        await request(process, 1, "initialize", {"clientInfo": {"name": "codex_usage", "version": "1.0.0"}})
        process.stdin.write(b'{"method":"initialized","params":{}}\n')
        await process.stdin.drain()
        result = await request(process, 2, "account/read", {"refreshToken": False})
        account = result.get("account")
        if not account:
            raise CodexError("未登入或目前的 App Server 無法取得帳號資訊。請檢查 Codex 登入狀態。")
        mode = account.get("type", "unknown")
        print(f"登入模式：{mode}")
        if mode == "chatgpt":
            print(f"訂閱方案：{account.get('planType', 'unknown')}")
        elif mode == "apiKey":
            print("API 模式：ChatGPT 訂閱額度與 API 帳單餘額屬於不同資料。")
        else:
            print("目前登入類型的用量資料可能不受支援。")
        try:
            result = await request(process, 3, "account/rateLimits/read", {})
        except CodexError as error:
            print(f"用量無法取得：{error}")
            return
        snapshot = result.get("rateLimits") or {}
        print("查詢時間：", datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"))
        show_window("主要時段", snapshot.get("primary"))
        show_window("次要時段", snapshot.get("secondary"))
        credits = snapshot.get("credits")
        if credits:
            balance = credits.get("balance")
            print("Codex credits：", "無上限" if credits.get("unlimited") else (balance if balance is not None else "未提供數值"))
        if not snapshot.get("primary") and not snapshot.get("secondary"):
            print("此帳號目前沒有回傳時段額度；不能據此推算 API 帳單餘額或訂閱額度。")
    finally:
        if process.returncode is None:
            process.terminate()
        await process.wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (CodexError, asyncio.TimeoutError, OSError) as error:
        print(f"無法讀取 Codex 資料：{error or '連線逾時，請稍後再試。'}", file=sys.stderr)
        sys.exit(1)
