#include "UI/Scenes/ClockScene.h"

#include <cstdio>
#include <time.h>

#include <esp_heap_caps.h>

#include "Config.h"

namespace {
constexpr time_t TAIPEI_UTC_OFFSET_SECONDS = 8 * 60 * 60;
constexpr time_t MIN_VALID_UNIX_TIME = 1704067200; // 2024-01-01 UTC。
constexpr uint32_t CLOCK_REFRESH_MS = 1000;

const char *const WEEKDAYS[] = {"SUNDAY", "MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"};
const char *const MONTHS[] = {"JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"};
}

// 初始化 LVGL 顯示驅動與深色數位時鐘頁。
// 輸出：bool，初始化是否成功。
bool ClockScene::initialize() {
    lv_init();

    constexpr size_t drawBufferPixels = SCREEN_WIDTH * DRAW_BUFFER_LINES;
    drawBuffer = static_cast<lv_color_t *>(heap_caps_malloc(
        drawBufferPixels * sizeof(lv_color_t),
        MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA
    ));
    if (drawBuffer == nullptr) {
        Serial.println("[ClockScene] LVGL draw buffer allocation failed");
        return false;
    }

    lv_disp_draw_buf_init(&lvDrawBuffer, drawBuffer, nullptr, drawBufferPixels);
    lv_disp_drv_init(&lvDisplayDriver);
    lvDisplayDriver.hor_res = SCREEN_WIDTH;
    lvDisplayDriver.ver_res = SCREEN_HEIGHT;
    lvDisplayDriver.draw_buf = &lvDrawBuffer;
    lvDisplayDriver.flush_cb = flushCallback;
    lvDisplayDriver.rounder_cb = rounderCallback;
    lvDisplayDriver.user_data = this;
    lvDisplay = lv_disp_drv_register(&lvDisplayDriver);
    if (lvDisplay == nullptr) {
        Serial.println("[ClockScene] LVGL display registration failed");
        heap_caps_free(drawBuffer);
        drawBuffer = nullptr;
        return false;
    }

    lv_obj_t *screen = lv_scr_act();
    lv_obj_set_style_bg_color(screen, lv_color_hex(0x0A1322), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_clear_flag(screen, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *accent = lv_obj_create(screen);
    lv_obj_remove_style_all(accent);
    lv_obj_set_size(accent, 36, 3);
    lv_obj_set_style_bg_color(accent, lv_color_hex(0x55D6BE), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(accent, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_style_radius(accent, LV_RADIUS_CIRCLE, LV_PART_MAIN);
    lv_obj_align(accent, LV_ALIGN_TOP_LEFT, 24, 25);

    lv_obj_t *heading = lv_label_create(screen);
    lv_label_set_text(heading, "TAIPEI  /  LOCAL TIME");
    lv_obj_set_style_text_color(heading, lv_color_hex(0x8FA4B9), LV_PART_MAIN);
    lv_obj_set_style_text_font(heading, &lv_font_montserrat_14, LV_PART_MAIN);
    lv_obj_align(heading, LV_ALIGN_TOP_LEFT, 24, 38);

    timeLabel = lv_label_create(screen);
    lv_label_set_text(timeLabel, "--:--");
    lv_obj_set_style_text_color(timeLabel, lv_color_hex(0xF2F6FC), LV_PART_MAIN);
    lv_obj_set_style_text_font(timeLabel, &lv_font_montserrat_48, LV_PART_MAIN);
    lv_obj_align(timeLabel, LV_ALIGN_CENTER, 0, -10);

    detailsLabel = lv_label_create(screen);
    lv_label_set_text(detailsLabel, "WAITING FOR NETWORK TIME");
    lv_obj_set_style_text_color(detailsLabel, lv_color_hex(0x55D6BE), LV_PART_MAIN);
    lv_obj_set_style_text_font(detailsLabel, &lv_font_montserrat_14, LV_PART_MAIN);
    lv_obj_align(detailsLabel, LV_ALIGN_CENTER, 0, 53);

    lastTickMs = millis();
    lastClockUpdateMs = lastTickMs - CLOCK_REFRESH_MS;
    ready = true;
    updateClockText();
    lv_refr_now(lvDisplay);
    return true;
}

// 更新 LVGL 時間並執行待處理的畫面刷新。
// 輸入：無。
void ClockScene::update() {
    if (!ready) return;

    const uint32_t now = millis();
    lv_tick_inc(now - lastTickMs);
    lastTickMs = now;

    if (static_cast<uint32_t>(now - lastClockUpdateMs) >= CLOCK_REFRESH_MS) {
        lastClockUpdateMs = now;
        updateClockText();
    }
    lv_timer_handler();
}

// 要求 LVGL 重畫目前時鐘頁。
// 輸入：無。
void ClockScene::redraw() {
    if (ready) lv_obj_invalidate(lv_scr_act());
}

// 將 LVGL 部分畫面同步送到 TFT，DMA 完成後再釋放 LVGL 緩衝區。
// driver：LVGL 顯示驅動；area：更新範圍；colors：RGB565 像素資料。
void ClockScene::flushCallback(lv_disp_drv_t *driver, const lv_area_t *area, lv_color_t *colors) {
    auto *scene = static_cast<ClockScene *>(driver->user_data);
    const int width = area->x2 - area->x1 + 1;
    const int height = area->y2 - area->y1 + 1;
    scene->display.drawArea(
        area->x1,
        area->y1,
        width,
        height,
        reinterpret_cast<uint16_t *>(colors)
    );
    lv_disp_flush_ready(driver);
}

// 將 LVGL 更新區塊擴成全寬、4 行對齊，符合 RGB565 DMA 條帶傳輸條件。
// driver：LVGL 顯示驅動；area：LVGL 即將刷新的範圍。
void ClockScene::rounderCallback(lv_disp_drv_t *, lv_area_t *area) {
    area->x1 = 0;
    area->x2 = SCREEN_WIDTH - 1;
    area->y1 = static_cast<lv_coord_t>(area->y1 & ~static_cast<lv_coord_t>(3));
    area->y2 = static_cast<lv_coord_t>((area->y2 + 3) & ~static_cast<lv_coord_t>(3));
    if (area->y2 >= SCREEN_HEIGHT) area->y2 = SCREEN_HEIGHT - 1;
}

// 依目前 UTC 系統時間更新台北時分、秒與日期；校時前顯示等待狀態。
// 輸入：無。
void ClockScene::updateClockText() {
    const time_t utcNow = time(nullptr);
    if (utcNow < MIN_VALID_UNIX_TIME) {
        lv_label_set_text(timeLabel, "--:--");
        lv_label_set_text(detailsLabel, "WAITING FOR NETWORK TIME");
        return;
    }

    const time_t taipeiNow = utcNow + TAIPEI_UTC_OFFSET_SECONDS;
    tm localTime{};
    if (gmtime_r(&taipeiNow, &localTime) == nullptr) {
        lv_label_set_text(timeLabel, "--:--");
        lv_label_set_text(detailsLabel, "TIME UNAVAILABLE");
        return;
    }

    char timeText[6]{};
    snprintf(timeText, sizeof(timeText), "%02d:%02d", localTime.tm_hour, localTime.tm_min);
    lv_label_set_text(timeLabel, timeText);

    char detailsText[40]{};
    snprintf(
        detailsText,
        sizeof(detailsText),
        "%02d SEC  /  %s, %s %02d",
        localTime.tm_sec,
        WEEKDAYS[localTime.tm_wday],
        MONTHS[localTime.tm_mon],
        localTime.tm_mday
    );
    lv_label_set_text(detailsLabel, detailsText);
}
