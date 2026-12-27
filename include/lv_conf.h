#ifndef LV_CONF_H
#define LV_CONF_H

// LVGL 8.4 最小設定：與 TFT_eSPI RGB565 傳輸格式相同。
#define LV_COLOR_DEPTH 16
#define LV_COLOR_16_SWAP 0

// 時鐘頁使用的內建字型。
#define LV_FONT_MONTSERRAT_14 1
#define LV_FONT_MONTSERRAT_16 1
#define LV_FONT_MONTSERRAT_48 1
#define LV_FONT_DEFAULT &lv_font_montserrat_14

// 顯示頁不輸出 LVGL 除錯訊息；時間 tick 由 UiTask 更新。
#define LV_USE_LOG 0
#define LV_TICK_CUSTOM 0

#endif // LV_CONF_H
