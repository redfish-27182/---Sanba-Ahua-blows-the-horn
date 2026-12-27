#pragma once

#include <TFT_eSPI.h>
#include <lvgl.h>

#include "Display/DisplayDriver.h"

class ClockScene {
public:
    explicit ClockScene(DisplayDriver &display) : display(display) {}

    // 初始化 LVGL、局部 RGB565 緩衝區與時鐘頁。
    // 輸出：bool，初始化是否成功。
    bool initialize();

    // 更新 LVGL tick、時鐘文字並執行 LVGL timer。
    // 輸入：無。
    void update();

    // OTA 對話框關閉後要求重繪整個時鐘頁。
    // 輸入：無。
    void redraw();

private:
    static constexpr uint16_t DRAW_BUFFER_LINES = 20;

    DisplayDriver &display;
    lv_color_t *drawBuffer = nullptr;
    lv_disp_draw_buf_t lvDrawBuffer{};
    lv_disp_drv_t lvDisplayDriver{};
    lv_disp_t *lvDisplay = nullptr;
    lv_obj_t *timeLabel = nullptr;
    lv_obj_t *detailsLabel = nullptr;
    uint32_t lastTickMs = 0;
    uint32_t lastClockUpdateMs = 0;
    bool ready = false;

    static void flushCallback(lv_disp_drv_t *driver, const lv_area_t *area, lv_color_t *colors);
    static void rounderCallback(lv_disp_drv_t *driver, lv_area_t *area);
    void updateClockText();
};
