#pragma once

#include <Arduino.h>

// 將已訂閱的 MQTT 原始訊息轉成 UiTask 可處理的固定大小事件。
// 回傳：bool，是否成功辨識、驗證並轉送事件。
bool MqttEventRouter_Route(
    const char *topic,
    const uint8_t *payload,
    size_t length,
    const char *weatherTopic
);
