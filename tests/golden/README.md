# tests/golden — 共用驗收案例

ROADMAP 的每個 milestone 都用這組固定案例驗收（同樣輸入，各 stage 驗自己那段）。

| ID | 案例 | 預期 |
|---|---|---|
| **GC1** | USART2 RX 從 PA8 搬到 PA10（來自 plan.csv） | happy path → generate 新 group |
| **GC2** | I2C1 啟用（baseline disabled → okay） | 新 peripheral → generate |
| **GC3** | 某 peripheral 腳位 == 既有 group | → reuse，不生 group |
| **GC4** | plan 用到 protected pin（如 PD2） | Stage1 擋下 → `PROTECTED_GPIO_CONFLICT` |
| **GC5** | plan 給不合法 AF（PB12→SPI3，af_table 查無） | Stage1 擋下 → AF/signal invalid |
| **GC6** | 移除 require 的 boot peripheral（如 SDMMC1） | Stage1 擋下 → `REQUIRE_CONFLICT` |

實作各 milestone 時，在此放對應的輸入 plan（小 csv）與 expected 輸出，供自動化測試比對。
