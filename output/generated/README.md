# output/generated/ — Stage 3/4 產物

DTS Patch Agent 跑完後，所有生成與驗證的產物放這裡。

## 兩個主檔（你最常看的）

| 檔案 | 是什麼 | 用途 |
|---|---|---|
| **`stm32mp257f-ev1.generated.dts`** | **合併結果**：原始 baseline DTS ＋ patch 套用後的**完整 DTS**（內含結尾的 managed region） | 人類閱讀 / 直接 `dtc` 編譯 / 對照檢查 |
| **`generated.patch`** | **patch**：在 board 檔結尾 append **一個 managed region**，內含**多個小片段**（每個 peripheral 一段：pinctrl group ＋ `&node` override） | 給 Yocto `devtool` / `bbappend`：`SRC_URI += "file://generated.patch"` |

> 「很多小段」＝ managed region 內每個 peripheral 一個片段；物理上打包成**一個** patch
> 檔（一個 `SRC_URI` entry、原子套用、好 review/rollback）。

## 支援檔（程式 / 報告）

| 檔案 | 是什麼 |
|---|---|
| `structured_edits.json` | patch 的程式可讀版：每個小段一個 edit（add_pinctrl_block / update_node …） |
| `generation_report.json` | Stage 3 報告：reuse/generate、AF 來源、電氣屬性來源、warnings、LLM 使用 |
| `validation_report.json` | Stage 4 報告：pass/fail、failed_stage、error_type、file、line |

## 關係圖

```
baseline/dts/stm32mp257f-ev1.dts  ──┐
                                     ├─(Stage3)─► generated.patch ──┐
output/plan/plan.csv ───────────────┘                              │
                                                                    ├─► stm32mp257f-ev1.generated.dts
                                          (套用 = 合併) ────────────┘        │
                                                                        (Stage4) dtc / 驗證
                                                                              │
                                                                  validation_report.json
```

## 備註

- 每次跑會覆寫此目錄的檔案。若要保留多次結果做比較，未來可改成
  `output/generated/<run-id>/`（per-run 子目錄）。
- 送進 Yocto 的是 **`generated.patch`**（透過 bbappend）；
  `stm32mp257f-ev1.generated.dts` 是給人看 / 本地 `dtc` 驗證用的完整結果。
