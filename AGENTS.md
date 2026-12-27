# 指引
CYD；TFT_eSPI 55MHz DMA；繁中註解。
架構：main/Tasks；Touch→inputQueue→UiTask→DisplayDriver；地圖 SceneManager/GameScene/TileRenderer；MapLoader：SD→SRAM；MQTT MqttTask。
完成：地圖合成/RGB565快取/DMA（1d717d0）。目前無LVGL，試作已移除。
決策：地圖保留；未來LVGL在UiTask共用DisplayDriver；Guider檔放generated/，不用lib/。
待辦：重建時鐘，編譯燒錄測顯示/觸控/DMA，再整合。
