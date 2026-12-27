#pragma once

#include <TFT_eSPI.h>
#include <freertos/FreeRTOS.h>

#include "UI/PromptDialog.h"

// 啟動包含 LVGL 時鐘與 OTA 流程的 UiTask。
void UiTask_Start(
    TFT_eSPI &tft, 
    PromptDialog &dialog, 
    UBaseType_t priority, 
    BaseType_t core
);
