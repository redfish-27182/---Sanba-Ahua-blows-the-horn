#include "UI/UiTask.h"
#include "App/AppMessages.h"
#include "App/AppQueues.h"
#include "Display/DisplayDriver.h"
#include "EventTypes.h"
#include "Network/MqttTask.h"
#include "UI/Scenes/ClockScene.h"
#include "UpdateManager/UpdateManager.h"

#include <SD.h>
#include <SPI.h>

namespace {
struct UiTaskContext { TFT_eSPI *tft; PromptDialog *dialog; };
constexpr uint32_t UI_TASK_STACK_BYTES = 8192;

// 執行 LVGL 時鐘、觸控事件與 OTA 流程。
// parameter：void*，啟動時傳入的 UiTaskContext；無回傳值。
void uiTask(void *parameter) {
    
    // 取得啟動時傳入的 TFT 與 PromptDialog，並釋放記憶體。
    const UiTaskContext context = *static_cast<UiTaskContext *>(parameter);
    delete static_cast<UiTaskContext *>(parameter);
    DisplayDriver display(*context.tft);
    SD.end();
    SPI.end();
    display.enableDma();

    ClockScene clock(display);
    const bool clockReady = clock.initialize();
    if (!clockReady) {
        display.showMessage("Clock UI initialization failed.");
    }
    MqttTask_RequestBootWifiScan();
    
    // 清除時鐘頁啟動前累積的觸控事件；此 MVP 暫不提供時鐘操作。
    InputEvent input{};
    while (inputQueue && xQueueReceive(inputQueue, &input, 0) == pdTRUE) {}
    for (;;) {
        // 有界處理 UI 事件，避免單一來源的事件阻塞觸控。
        for (int i = 0; uiEventQueue && i < 4; ++i) {
            UiEvent event{};
            if (xQueueReceive(uiEventQueue, &event, 0) != pdTRUE) {
                break;
            }
            if (event.type == UiEventType::FIRMWARE_UPDATE) {
                if (UpdateManager_Handle(event.firmware, *context.tft, *context.dialog)) {
                    while (inputQueue && xQueueReceive(inputQueue, &input, 0) == pdTRUE) {}
                    if (clockReady) clock.redraw();
                    else display.showMessage("Clock UI initialization failed.");
                }
            }
        }
        // 有界清空觸控事件，避免無操作時 Queue 填滿。
        for (int i = 0; inputQueue && i < 10 && xQueueReceive(inputQueue, &input, 0) == pdTRUE; ++i) {
            // 時鐘頁目前為唯讀畫面。
        }
        if (clockReady) clock.update();
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}
}

// 啟動包含遊戲與 OTA 流程的 UI Task。
void UiTask_Start(
    TFT_eSPI &tft, 
    PromptDialog &dialog, 
    UBaseType_t priority, 
    BaseType_t core
) {
    auto *context = new UiTaskContext{&tft, &dialog};
    xTaskCreatePinnedToCore(
        uiTask, 
        "UiTask", 
        UI_TASK_STACK_BYTES,
        context, 
        priority, 
        nullptr, 
        core
    );
}
