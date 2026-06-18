# DTS Patch Agent — 開發計劃 (Milestones)

依 `plan.md` (v2) 的五階段架構拆成可獨立驗收的 milestone。每個 milestone 標明
**對應框架步驟**、**做什麼**、**產出**、**驗收方式**、**依賴**。

> 大框架(plan.md §10):
> `輸入 → Stage1 Validation Harness → Stage2 Target Resolution →
>  Stage3 Patch Generation → Stage4 Patch Validation → Stage5 Repair → 輸出`

---

## 共用驗證資產：Golden Cases

所有 milestone 都用這組固定測試案例驗收(放 `tests/golden/`)：

| ID | 案例 | 預期 |
|---|---|---|
| **GC1** | USART2 RX 從 PA8 搬到 PA10 (來自 plan.csv) | happy path → generate 新 group |
| **GC2** | I2C1 啟用 (baseline disabled → okay) | 新 peripheral → generate |
| **GC3** | 某 peripheral 腳位 == 既有 group | → reuse,不生 group |
| **GC4** | plan 用到 protected pin (如 PD2) | Stage1 擋下 → `PROTECTED_GPIO_CONFLICT` |
| **GC5** | plan 給不合法 AF (PB12→SPI3,af_table 查無) | Stage1 擋下 → AF/signal invalid |
| **GC6** | 移除 require 的 boot peripheral (如 SDMMC1) | Stage1 擋下 → `REQUIRE_CONFLICT` |

---

## M0 — 資料與 Baseline 基礎　✅ 已完成

- **框架步驟**：輸入準備（plan.md §3/§4）
- **做什麼**：下載官方 ST kernel DTS、建立全部 data 檔與抽取工具。
- **產出**：`data/<board>/`（base + baseline/ + dts_generation/）、
  `tools/{derive_alias,extract_board_data,grab_kernel_dts}.py`。
- **驗收**（皆已通過）：
  - baseline DTS `gcc -E` 預處理 0 unresolved；與官方上游逐字相同。
  - `baseline.csv` ↔ DTS 61/61 一致。
  - `gpio_pins/board_config/dts_property_bindings` 經兩輪對抗驗證。

---

## M1 — 共用 Baseline DTS Parser

- **框架步驟**：跨 Stage 2/3/4 的共用基礎模組（plan.md §6.2）
- **做什麼**：把 `extract_board_data.py` 內的 parser 抽成 reusable 模組，產生
  結構化 DTS index：
  - pinctrl group：`label → [{pin, af, signal, electrical_props}]`
  - node override：`&label → {status, pinctrl-0/1/2, props, deletions, children}`
  - node def（SoC dtsi）：`label → {compatible, reg, #cells}`
  - 全 label 集合、family 對照。
- **產出**：`src/dts/parser.py`、`src/dts/index.py`（給後續 stage import）。
- **驗收**：單元測試 —
  - `usart2_pins_a` 解出 `PA4/AF6/USART2_TX` + 電氣屬性 `bias-disable…`。
  - `&usart2` → `status=okay, pinctrl-0=&usart2_pins_a`。
  - 全 label 集合含 `usart2, m_can1, ommanager…`。
  - 對 9 個 dts 檔 round-trip 不漏節點；comment/`/delete-property` 正確處理。
- **依賴**：M0。

---

## M2 — Stage 1：Validation Harness

- **框架步驟**：Stage 1（plan.md §5）
- **做什麼**：解析 `plan.csv`/`baseline.csv` → `validated_plan_ir`；用
  `af_table` 驗 pin/af/signal、`peripheral_profiles` 驗 required signals、
  `gpio_pins`/`require` 建 `board_regression_checks`；輸出
  `expected_dts_requirements`。
- **產出**：`src/stage1_harness.py`、輸出 `validated_plan_ir.json` 等。
- **驗收**：
  - **GC1**：plan.csv → `validated_plan_ir`（USART2 TX=PA4/AF6, RX=PA10/AF6 通過 af 驗證）。
  - **GC4/GC5/GC6**：各自回正確 `error_type` 並阻止往下。
  - required signal 不齊 → `incomplete pinmux set` error。
- **依賴**：M0（資料）、部分 M1。

---

## M3 — Stage 2：Target Resolution

- **框架步驟**：Stage 2（plan.md §6，取代 localization）
- **做什麼**：alias 查 `&node` → 用 M1 parser 取 node 現狀 → reuse/generate 決策 →
  conflict 偵測。
- **產出**：`src/stage2_resolve.py`、`resolution.json`。
- **驗收**：
  - **GC1**：`&usart2`, existing_pinctrl_0=`&usart2_pins_a`,
    existing_group_set=`[(PA4,6),(PA8,8)]`, hint=`generate`。
  - **GC2**：`&i2c1`, `enabled_in_baseline=false`, hint=`generate`。
  - **GC3**：hint=`reuse`，給出既有 group label。
  - conflict 案例：被佔用的 pin → 標 conflict + resolution（或停）。
- **依賴**：M1。

---

## M4 — Stage 3：Patch Generation

- **框架步驟**：Stage 3（plan.md §7）
- **做什麼**：渲染 managed region（pinctrl group + node override），電氣屬性走
  §7.5 四層優先序，套到 board 檔副本，產出 generated DTS/patch/reports。
  *(可選子任務：從 baseline pinctrl 自動生 `electrical_defaults.json` 作 Priority-3 fallback。)*
- **產出**：`src/stage3_generate.py`，寫入 `output/generated/`：
  `stm32mp257f-ev1.generated.dts`（合併結果）、`generated.patch`（多小段）、
  `structured_edits.json`、`generation_report.json`。
- **驗收**：
  - **GC1**：產出的 managed region == `plan.md §7.12` 範例
    （`usart2_pins_generated`, PA4/AF6 + PA10/AF6, 電氣屬性抄自 baseline）。
  - generated.dts `gcc -E` 預處理通過、0 unresolved include。
  - **GC3**：reuse 案例不產 group，只更新 node。
  - report：`lm_used=false`、每筆有 `af_source` + `electrical_source`。
- **依賴**：M1, M2, M3。

---

## M5 — Stage 4：Patch Validation

- **框架步驟**：Stage 4（plan.md §8）
- **前置**：`brew install dtc`（Stage 4 build check 需要）。
- **做什麼**：套 patch → target / regression / structural checks → `dtc` compile。
- **產出**：`src/stage4_validate.py`、`output/generated/validation_report.json`。
- **驗收**：
  - **GC1** generated.dts：plan consistency pass、protected/require pass、
    無 duplicate label、phandle 可解析、**`dtc -I dts -O dtb` 成功**。
  - 注入錯誤（壞 label / 重複 label / 拔 status / 改 AF）→ 回正確
    `error_type` + `failed_file` + `line`。
- **依賴**：M4 +（dtc 已安裝）。

---

## M6 — Stage 5：Error-feedback Repair

- **框架步驟**：Stage 5（plan.md §9）
- **做什麼**：error classifier → ReGeneration 迴圈（retry limit 3）；
  `REQUIRE_CONFLICT`/`PROTECTED_GPIO_CONFLICT` → 停下問人。
- **產出**：`src/stage5_repair.py`、迴圈控制 + `failure_report.json`。
- **驗收**：
  - 注入可修錯誤（AF 寫錯）→ classifier=`AF_MISMATCH` → ReGeneration →
    ≤3 次後 Stage 4 pass。
  - 注入 `REQUIRE_CONFLICT` → 立即停、輸出 failure report、不亂改。
  - 超過 retry 上限 → 輸出 failure report 請人工。
- **依賴**：M4, M5。

---

## M7 — End-to-End Orchestration + CLI

- **框架步驟**：最終流程（plan.md §10）
- **做什麼**：串接 Stage 1→5，單一 CLI 入口，吃 `plan.csv` 出 `generated.patch`
  + 三份 report。
- **產出**：`src/run_agent.py`（CLI，如 `--plan output/plan/plan.csv`）。
- **驗收**：
  - 全 `plan.csv`（多 peripheral：USART2/SDMMC/OCTOSPI/FDCAN/ETH…）跑完，
    generated.patch 的 DTS `dtc` compile pass、所有 validation pass。
  - 失敗案例（含 GC4–GC6）→ 清楚的 failure report，不產出壞 patch。
- **依賴**：M2–M6。

---

## M8 —（stretch）Yocto Build 驗證

- **框架步驟**：最終目標（plan.md §2 原則 5）
- **做什麼**：把 `generated.patch` 包成 `bbappend`
  （`SRC_URI += "file://0001-….patch"`），在 build 機器以 devtool/bitbake 套用。
- **產出**：`meta-test-app` 內的 patch + bbappend；build log。
- **驗收**：
  - patch 經 `devtool` 乾淨套上 `linux-stm32mp`。
  - `bitbake` kernel DTB 編譯通過（理想：build 出 image）。
  - 開機 `dmesg` 看到目標 peripheral 啟用於新腳位。
- **依賴**：M7 + build 機器。

---

## 依賴圖

```
M0 ✅
 └─ M1 (parser)
     ├─ M2 (Stage1) ─┐
     ├─ M3 (Stage2) ─┤
     │                ├─ M4 (Stage3) ─ M5 (Stage4) ─ M6 (Stage5)
     │                │                                   │
     └────────────────┴─────────── M7 (E2E CLI) ──────────┘
                                         └─ M8 (Yocto, stretch)
```

## 關鍵里程碑（demo 點）

- **M4 完成**：能對 USART2 產出正確、cpp-clean 的 generated DTS（核心價值已成立）。
- **M7 完成**：完整 plan.csv → 可 build 的 patch + 全驗證綠燈（產品可用）。
- **M8 完成**：真的 Yocto build 出 image（最終目標達成）。
