# DTS Patch Agent — 實作計畫 (v2)

> 本版本是在 v1（PatchPilot-style 簡化版）基礎上，依照實際 board
> (STM32MP257F-EV1) 與 OpenSTLinux BSP 的現況修訂。最重要的修訂：
> **localization 從「LLM 搜尋」降級成「查表 + 解析」的確定性步驟**，並把
> 生成策略固定為 **單一 board 檔 + managed-region 附加**。

---

## 0. 與 v1 的主要差異

| v1 | v2（本版） |
|---|---|
| Stage 2：file-level + node-level localization（LLM 風格搜尋） | Stage 2：**Target Resolution**（確定性查表 + 解析，無 LLM） |
| patch 可能改多個 `.dts/.dtsi` | 改動**永遠**落在單一 board 檔 `stm32mp257f-ev1.dts` |
| 插入點需定位 | **managed-region 附加在檔尾**，冪等、整塊取代 |
| AF 需查詢 | plan.csv **已含 af**，降為「驗證」 |
| Stage 5：ReGeneration + ReLocalization | ReLocalization 幾乎消失（檔固定、label 全可見），主要剩 ReGeneration |
| peripheral 名 = node label | 需 **alias 表**（FDCAN1→`&m_can1`、OCTOSPIM→`&ommanager`…） |

---

## 1. 系統概述

本系統根據結構化的 pin assignment plan 產生 DTS patch，套用到 baseline DTS，
最終讓 OpenSTLinux Yocto 能 build 出 image。整體流程：

```
Input files
  ↓
1. Predefined Validation Harness     （確定性）
  ↓
2. Target Resolution                 （確定性，取代 localization）
  ↓
3. DTS Patch Generation              （模板為主，LLM 選用 fallback）
  ↓
4. DTS Patch Validation              （確定性 + dtc/Yocto build）
  ↓
5. Error-feedback Repair             （唯一真正需要 LLM 的地方）
  ↓
Output: generated.dts / generated.patch / reports
```

DTS 生成任務的輸入已是結構化資料，因此不需要 LLM 生成 PoC；改用預先寫好的
deterministic validation harness 檢查生成結果。

---

## 2. 核心設計原則

1. **能確定性的就不交給 LLM。** Happy path 0 次 LLM 呼叫；LLM 只在缺 template /
   缺電氣屬性 / 罕見屬性 / 修錯時，做 schema-constrained 的受限補全。
2. **單一 board 檔。** 所有生成內容只寫進 `stm32mp257f-ev1.dts`，不動共用的 SoC /
   pinctrl dtsi。理由：board-specific、好 review/rollback、devtool patch 乾淨。
3. **managed-region 附加。** 生成內容包進有界區塊附加在檔尾：冪等（重生成 = 整塊
   取代）、覆寫一定生效（DTS 後者覆寫前者）、不需找插入點、label 全域可見不會有
   include scope 問題。
4. **pinmux-only scope（第一版）。** 只處理「走 GPIO alternate-function 多工」的
   peripheral（af_table 有的）。沒有 `STM32_PINMUX` 的板級描述節點（hdmi-connector、
   外掛 IC、graph endpoint、regulator…）一律不碰。
5. **整合方式 = patch + bbappend。** 產物 `generated.patch` 對接 BSP 的
   `devtool finish` / `SRC_URI += "file://...patch"` 流程。

---

## 3. 系統輸入

### 3.1 已存在的檔案

| 檔案 | 用途 |
|---|---|
| `output/plan/plan.csv` | **new plan**：solver 產生的新 pin assignment（含 `peripheral,signal,pin,af`） |
| `data/stm32mp257f-ev1/baseline/baseline.csv` | **baseline plan**：從原始 DTS 抽出的既有 assignment |
| `data/stm32mp257f-ev1/baseline/dts/` | **baseline DTS**（官方 ST，見 §4） |
| `data/stm32mp257f-ev1/af_table.json` | pin × AF → signal，驗證 pin/AF/signal 合法性 |
| `data/stm32mp257f-ev1/peripheral_profiles.json` | 每個 family 的 required/optional signals 與 mode |
| `data/stm32mp257f-ev1/require.json` | boot-required signals / peripherals（不可破壞） |
| `data/stm32mp257f-ev1/gpio_pins.json` | protected GPIO pins（由 `tools/extract_board_data.py` 從 DTS 抽出；含 `reserved_by_disabled_only`） |
| `data/stm32mp257f-ev1/dts_generation/peripheral_node_alias.json` | **peripheral 名 → DTS node label**（由 `tools/derive_alias.py` 自動產生） |
| `data/stm32mp257f-ev1/dts_generation/board_config.json` | board-specific 設定（`tools/extract_board_data.py`；含 child slave devices、`_needs_board_doc`） |
| `data/stm32mp257f-ev1/dts_generation/dts_property_bindings.json` | per-family 額外屬性模板（同工具；status-aware + SoC 結構屬性） |

> **data 目錄結構**：`data/<board>/` 下分三層 —— 頂層為 **基礎/solver 約束資料**
> (af_table、all_peripheral、peripheral_profiles、require、gpio_pins)；
> `baseline/` 為**官方預設快照**(dts/、baseline.csv、offiicial_dts_peripheral、
> signal_to_pin)；`dts_generation/` 為**只有 render 階段需要的資料**
> (alias、board_config、dts_property_bindings)。
| `data/stm32mp257f-ev1/all_peripheral.json` | 全 peripheral 清單 |
| `data/stm32mp257f-ev1/baseline/offiicial_dts_peripheral.json` | 官方 DTS 啟用的 peripheral → signal 參考 |
| `data/stm32mp257f-ev1/baseline/signal_to_pin.json` | signal → pin 對照 |

### 3.2 仍待補充

- `board_config.json` 的 `_needs_board_doc` 欄位（connector 路由等）需要 EV1 板手冊 /
  schematic 才能補；其餘已從 baseline DTS 自動抽出。
- `gpio_pins.json` / `board_config.json` / `dts_property_bindings.json` 皆由
  `tools/extract_board_data.py` 重跑即可重建（DTS 為唯一真實來源）。

---

## 4. Baseline DTS

- **來源**：OpenSTLinux kernel recipe `linux-stm32mp`，從 build 機器
  `devtool modify` workspace 取得（git head `5d10a6df`，branch `devtool`，
  即 ST base + recipe patches 的真實 build 樹）。與官方上游
  `STMicroelectronics/linux@v6.6-stm32mp` 的 `stm32mp257f-ev1.dts` **逐字相同**。
- **只有 kernel DT**（`arch/arm64/boot/dts/st/`）。U-Boot DT（`u-boot-stm32mp`,
  `arch/arm/dts/`）與 TF-A DT 不在此範圍。
- **三層結構**（後者覆寫前者）：
  - 節點**定義**：SoC dtsi（如 `stm32mp251.dtsi` 的 `usart2: serial@400e0000`），預設 `disabled`。
  - pinctrl **群組**：`stm32mp25-pinctrl.dtsi`（如 `usart2_pins_a` 含 `STM32_PINMUX(...)`）。
  - 板級**啟用/覆寫**：`stm32mp257f-ev1.dts`（如 `&usart2 { status="okay"; pinctrl-0=<&...>; }`）。
- 細節與 provenance 見 `data/stm32mp257f-ev1/baseline/dts/MANIFEST.md`。
- 驗證：`gcc -E` 預處理通過（0 unresolved include）；`dtc` 尚未安裝（`brew install dtc`）。

---

## 5. Stage 1 — Predefined Validation Harness

確定性，準備後續驗證所需的檢查條件。

### 5.1 任務

1. 解析 `plan.csv` 與 `baseline.csv`。
2. 用 `af_table.json` 驗證每個 `(pin, af) → signal`：signal 存在、pin 支援該 AF。
3. 用 `peripheral_profiles.json` 檢查每個 peripheral 的 **required signals 是否齊全**。
4. 用 `gpio_pins.json` 檢查 protected pins 未被重新分配；用 `require.json` 檢查
   boot-required signals/peripherals 未被破壞。
5. **pin 可行性 / 衝突檢查**：同一 pin 不可同時被兩個 active signal 佔用；
   不合法的 pin↔signal（af_table 查無）直接擋下（例如「PB12 無法 mux 到 SPI3」）。
6. 確認 baseline DTS 可被 `cpp` 解析。

### 5.2 輸出

```
- validated_plan_ir          （peripheral → signal → pin → af，已驗證）
- expected_dts_requirements
- board_regression_checks    （protected pins / require / 不可動的節點）
- baseline_dts_index         （見 Stage 2 共用 parser）
```

---

## 6. Stage 2 — Target Resolution（取代 localization）

確定性查表 + 解析，**不使用 LLM**。把 v1 的 file-level + node-level localization
合併成一步。

### 6.1 任務

1. **Node 解析**：用 `peripheral_node_alias.json` 把 plan 的 peripheral 名翻成
   DTS node label（`USART2→&usart2`、`FDCAN1→&m_can1`、`OCTOSPIM→&ommanager`、
   `PCIE→&pcie_rc`…）。
2. **目標檔固定**：edit target = `stm32mp257f-ev1.dts`（常數）。
3. **Node 現狀解析**（解析 board 檔）：該 `&node` 目前有沒有 override？`status`？
   現有 `pinctrl-0`/`-1`/`-2`？是否 `enabled_in_baseline`？
4. **既有 pinctrl group candidates**：列出該 peripheral 在 `stm32mp25-pinctrl.dtsi`
   的既有 group 及其 `{(pin, af)}` 集合（供 Stage 3 判斷 reuse/generate）。
5. **Conflict 偵測**：plan 要用的 pin 是否被其他 enabled node 佔用；若衝突，依
   `require.json` 判定可否退讓，產生 resolution（例如「disable 既有 owner」）或
   標記為需停下問人。

### 6.2 共用模組：Baseline DTS Parser

Stage 2/3/4 共用。把 baseline 解析成結構：
```
pinctrl group: label → [ {pin, af, signal(from comment), electrical_props} ]
node override: &label → {status, pinctrl-0/-1/-2, extra_props}
node def:      label → {compatible, reg, address}
all labels:    set（撞名檢查用）
```

### 6.3 輸出（每個 peripheral）

```json
{
  "peripheral": "USART2",
  "target_node": "&usart2",
  "target_file": "stm32mp257f-ev1.dts",
  "enabled_in_baseline": true,
  "existing_pinctrl_0": "&usart2_pins_a",
  "existing_group_set": [["PA4","AF6"],["PA8","AF8"]],
  "reuse_or_generate_hint": "generate",
  "conflicts": []
}
```

> ReLocalization 在此架構下幾乎不會發生（檔固定、label 全可見），因此 Stage 5 不再
> 需要重做 localization。

---

## 7. Stage 3 — DTS Patch Generation

根據 Stage 1/2 已驗證、已定位的結果，產生可 build 的 DTS。核心原則：

- Happy path **不使用 LLM**，依賴 deterministic pipeline。
- 所有 pinmux 內容由 `validated_plan_ir`、`af_table.json`、baseline DTS、templates 產生。
- LLM 只作為 fallback（缺 template / 缺電氣屬性 / 罕見屬性 / 解釋 warning）。
- LLM **不**決定 pin 放哪、node 改哪、是否有 conflict、status okay/disabled。

### 7.0 輸入

來自 Stage 1（`validated_plan_ir`）與 Stage 2（target resolution）；baseline DTS 作為
參考來源（既有 group、既有 override、電氣屬性、family 屬性）；資料檔見 §3。

### 7.1 Group Signals by Peripheral

依 peripheral 分組（plan 已天然分組）。每個 group 對應
**一個 `&node` override + 0 或 1 個 generated pinctrl group**。以 peripheral 狀態為
單位生成，而非單一 signal。

### 7.2 Build Complete Required Pinmux Set

對每個 peripheral 建立完整 `{signal, pin, af}` 集合，且必須涵蓋該 peripheral 的
required signals。缺 required signal 時不生成，直接報錯：
```
ERROR: incomplete pinmux set for USART2. Missing signal: USART2_RX
```

### 7.3 Decide Pinctrl Strategy：Reuse vs Generate

比對「plan 完整 pinmux set」與「baseline 既有 group 的 set」：

- **Rule A — 完全相等 → Reuse**：直接 `pinctrl-0 = <&既有group>`，不生成 group。
- **Rule B — 任一不同 → Generate**：生成**完整**新 group `<node>_pins_generated`
  （不局部改 baseline group），因為 `pinctrl-0` 引用的是整個 group。

> **idle/sleep 處理（第一版策略）**：只主動管理 `pinctrl-0`(default)。若 baseline 的
> node 另有 `pinctrl-1/-2`(idle/sleep)，generate 時沿用 baseline 既有的 idle/sleep
> group label；不為 idle/sleep 另生成新 group（降低出錯面）。

### 7.4 Render Pinctrl Group（若 generate）

- **Pinmux macro**：`PA10 + AF6 → STM32_PINMUX('A', 10, AF6)`。必須輸出 macro，
  **不可**輸出展開後的數值（`<0x...>`）。
- **一 signal 一 pin 子節點**，命名穩定可重複（`pins1/pins2…` 或 `tx-pins/rx-pins…`）。

### 7.5 Electrical Property Selection（優先序）

1. **baseline 同 peripheral + 同 signal role**（依 signal role 對應，不是依 `pins1/pins2`
   名稱）。例：生成 `USART2_RX@PA10` → 複製 baseline `USART2_RX` 子節點的
   `bias-disable` 等。
2. **baseline 同 family + 同 signal type**（UART RX / I2C SCL / SPI MOSI…）。
3. **family profile default**（`peripheral_profiles.json` / 內建 default）：
   ```
   I2C SCL/SDA: bias-pull-up, drive-open-drain, slew-rate=<0>
   UART TX / SPI SCK,MOSI: bias-disable, drive-push-pull, slew-rate=<0>
   UART RX / SPI MISO:     bias-disable
   ```
4. **LLM fallback**（僅當以上全缺）：schema 受限輸出，例如
   `{"signal","electrical_properties":[...],"confidence","reason"}`；
   LLM **不可**決定 pin/AF/node/group/status/conflict；輸出須過 schema + allowlist 驗證。

### 7.6 Render Node Override

```dts
&usart2 {
    pinctrl-names = "default";
    pinctrl-0 = <&usart2_pins_generated>;   /* 或 reuse 時 <&usart2_pins_a> */
    status = "okay";
};
```

**Extra DTS properties** 來源優先序：baseline same node → `dts_property_bindings.json`
→ `peripheral_profiles.json` → LLM fallback。例：I2C `clock-frequency`、SDMMC
`bus-width`、SPI `cs-gpios`（僅當 board_config 已知）。無法 deterministic 取得的
required property → 回報 `NEEDS_MORE_INFO`，不猜。

### 7.7 Conflict-Aware Rendering

使用 Stage 2 的 conflict resolution 結果。若 resolution 指示停用既有 owner，渲染：
```dts
&uart4 { status = "disabled"; };
```
**Stage 3 只渲染、不決策**：被停用的節點必須已通過 `require.json` 檢查（非 boot-critical）。
若 Stage 2 未提供 resolution，Stage 3 不猜，報錯：
```
ERROR: unresolved pin conflict. Pin PA10 is used by UART4_TX and USART2_RX.
```

### 7.8 Managed Region Assembly

所有生成片段（generated groups → node overrides → disabled overrides → extra props）
包入有界區塊，建議先 group 後 node 以利人類閱讀：

```dts
// >>> stm-agent: managed region (DO NOT EDIT BY HAND) >>>
/*
 * Auto-generated by stm-agent (Stage 3).
 * Board: stm32mp257f-ev1
 * Requirement: USART2 -> TX=PA4, RX=PA10
 * Strategy:    USART2 = generate new pinctrl group
 * Validation:  AF table checked; conflict resolution applied
 */
...
// <<< stm-agent: managed region <<<
```

### 7.9 File Edit Strategy

對 board DTS 副本：**有舊 managed region → 整塊替換；沒有 → append 到 EOF**。
產出寫入 **`output/generated/`**：`stm32mp257f-ev1.generated.dts`、
`generated.patch`、`structured_edits.json`。

### 7.10 Post-Generation Validation（確定性）

- **語法**：managed region 括號完整、label 合法、reference 可解析、DTS 語法正確。
- **Pinctrl**：每個 pinmux 可回查 af_table；每個 signal 恰好一次；required signals 齊全；
  同一 pin 不在 active groups 重複；`pinctrl-0` label 存在；generated label 不與 baseline 撞名。
- **Node**：target `&node` 存在；`status="okay"`；`pinctrl-names`/`pinctrl-0` 存在；
  required extra props 存在；conflict resolution 節點已套用。
- **Build**：交給 Stage 4（dtc / kernel DT build / Yocto build）。

### 7.11 輸出（全部寫入 `output/generated/`）

```
output/generated/
├── stm32mp257f-ev1.generated.dts   ① 合併結果：原始 DTS + patch（完整可 build / 給人看）
├── generated.patch                 ② patch：一個 managed region 內含多段（devtool / bbappend）
├── structured_edits.json           patch 的程式可讀版（每段一個 edit）
└── generation_report.json          reuse/generate、AF 來源、電氣屬性來源、warnings、LLM 使用
```

`structured_edits.json` 範例：
```json
[
  { "type": "append_managed_region",
    "file": "stm32mp257f-ev1.dts",
    "region_id": "stm-agent",
    "content": "..." }
]
```

### 7.12 範例：USART2 RX 從 PA8 搬到 PA10

**Input**：plan `USART2_TX→PA4→AF6`、`USART2_RX→PA10→AF6`；baseline
`usart2_pins_a = {PA4/AF6 TX, PA8/AF8 RX}`。
**AF 驗證**：`PA4/AF6=USART2_TX ✓`、`PA10/AF6=USART2_RX ✓`。
**策略**：RX 不同 → generate 完整新 group。

```dts
// >>> stm-agent: managed region (DO NOT EDIT BY HAND) >>>
/*
 * Auto-generated by stm-agent (Stage 3).
 * Requirement: USART2 -> TX=PA4, RX=PA10
 * Strategy:    generate new pinctrl group
 * Reason:      RX pin differs from baseline usart2_pins_a
 */
&pinctrl {
    usart2_pins_generated: usart2-generated {
        pins1 {
            pinmux = <STM32_PINMUX('A', 4, AF6)>;   /* USART2_TX */
            bias-disable;
            drive-push-pull;
            slew-rate = <0>;
        };
        pins2 {
            pinmux = <STM32_PINMUX('A', 10, AF6)>;  /* USART2_RX */
            bias-disable;
        };
    };
};

&usart2 {
    pinctrl-names = "default";
    pinctrl-0 = <&usart2_pins_generated>;
    status = "okay";
};
// <<< stm-agent: managed region <<<
```

`generation_report.json`（節錄）：
```json
{
  "peripherals": [{
    "name": "usart2",
    "strategy": "generate",
    "generated_group": "usart2_pins_generated",
    "reason": "plan pinmux set differs from baseline usart2_pins_a",
    "pinmux": [
      {"signal":"USART2_TX","pin":"PA4","af":"AF6",
       "af_source":"af_table.json","electrical_source":"baseline:usart2_pins_a:USART2_TX"},
      {"signal":"USART2_RX","pin":"PA10","af":"AF6",
       "af_source":"af_table.json","electrical_source":"baseline:usart2_pins_a:USART2_RX"}
    ],
    "lm_used": false, "warnings": []
  }]
}
```

---

## 8. Stage 4 — DTS Patch Validation

1. 套用 `generated.patch` 到 baseline DTS（或直接用 `generated.dts`）。
2. **Target checks**：plan 每個 signal 都在生成 DTS 出現、配到正確 pin、用正確 AF；
   target node `status="okay"` 且 reference 正確 pinctrl label。
3. **Regression checks**：protected pins（`gpio_pins.json`）未被重分配；
   `require.json` required signals 未被移除；boot-critical 未被 disable；
   與 plan 無關的節點未被改動。
4. **Structural checks**：無 duplicate label、無 unresolved phandle、`pinctrl-0` 指向存在的
   label、generated group 在正確 parent 下、DTS 語法正確。
5. **Build checks**：`dtc` compile（需安裝 dtc）；環境允許時 Yocto build；分類 build log。

輸出 `output/generated/validation_report.json`（pass/fail、failed_stage、error_type、message、file、line）。

---

## 9. Stage 5 — Error-feedback Repair

validation 失敗時依 error 分類處置。在 v2 架構下，**ReLocalization 幾乎消失**
（檔固定、label 全可見、無插入點問題），主要剩 ReGeneration / Patch Repair。

### 9.1 Error Classifier

```
SYNTAX_ERROR            → ReGeneration
AF_MISMATCH             → ReGeneration
PROPERTY_FORMAT_ERROR   → ReGeneration
DUPLICATE_LABEL         → ReGeneration（改 generated label 命名）
LABEL_NOT_FOUND         → ReGeneration
PATCH_APPLY_FAILED      → ReGeneration（重抓 baseline / 重算 region）
REQUIRE_CONFLICT        → Stop, ask user
PROTECTED_GPIO_CONFLICT → Stop, ask user
```

### 9.2 ReGeneration / Patch Repair（唯一用 LLM 的地方）

輸入：current generated patch、validation error log、dtc error line、expected plan
mapping、AF lookup、local DTS context。輸出：repaired patch / updated generated DTS。
LLM 輸出仍須過 Stage 3.10 的 deterministic validation。

### 9.3 Retry Limit

```
max regeneration: 3
（relocalization 基本不需要；若真遇到，max 1，並優先報人工）
仍失敗 → 輸出 failure report，請人工 review。
```

---

## 10. 最終流程

```
Input files
  ↓
1. Predefined Validation Harness     （Stage 1，確定性）
  ↓
2. Target Resolution                 （Stage 2，確定性查表+解析）
  ↓
3. DTS Patch Generation              （Stage 3，模板為主 / LLM 選用）
  ↓
4. DTS Patch Validation              （Stage 4，確定性 + dtc/Yocto）
  ↓
5. Error-feedback Repair             （Stage 5，ReGeneration）
  ↓
Output:
  - output/generated/stm32mp257f-ev1.generated.dts
  - output/generated/generated.patch
  - output/generated/{generation_report,structured_edits,validation_report}.json
```

---

## 11. Scope

### 11.1 第一版支援（pinmux-only）

只處理「走 GPIO alternate-function 多工、af_table 有」的 controller：
```
USART / UART / LPUART / I2C / I3C / SPI / I2S / SDMMC / FDCAN / OCTOSPI / ETH(RGMII) / PWM
```
動作：controller node override + 已知 board-level 屬性 + GPIO reservation check。

### 11.2 第一版不支援（不可猜，需 device template）

外掛 IC / 板級拓樸節點，因為它們**不走 GPIO AF、沒有 `STM32_PINMUX`**：
```
Ethernet PHY、PMIC、audio codec、camera sensor、touch controller、USB hub、Wi-Fi、
HDMI bridge(如 adv7535)、hdmi-connector、DSI/LVDS 顯示鏈、regulator、graph endpoint
```
> 判斷準則：節點有沒有 `pinctrl-0` / `STM32_PINMUX`？有 → 可能是 target；
> 沒有（如 `hdmi: connector`）→ 純板級描述，跳過。

### 11.3 未來（Stage 3B / Device Node Generation）

若要支援外掛 IC，需新增：device binding templates、bus topology model、
compatible/reg/reset-gpios/interrupts/clocks/regulators、external device renderer。

### 11.4 最終原則

```
若 request 是 pinmux-only：       只用 deterministic generation。
若 deterministic 資料不足：       LLM 僅作受限 fallback。
若 request 需要外掛 IC 拓樸：     不猜，回 NEEDS_DEVICE_TEMPLATE 或路由到 device-node generation。
```

---

## 12. 與 PatchPilot 的差異

| PatchPilot | 本系統（v2） |
|---|---|
| LLM 生成 PoC code | 預先定義 deterministic validation harness |
| PoC 檢查 bug 重現 | plan/AF/require/gpio consistency checks |
| file–function–line localization | **確定性 Target Resolution（查表 + 解析）** |
| patch planning + generation | 模板為主，single-file + managed-region |
| 多 candidate + ranking | 第一版單一 patch + error feedback |
| test feedback refinement | dtc / Yocto / validation error refinement（主要 ReGeneration） |
```
