# src/patch_agent — DTS Patch Agent 程式骨架

技術實作放這裡。每個 milestone(見 `ROADMAP.md`)一個子套件,逐步填入。

## 結構

```
src/patch_agent/
├── config.py               所有檔案路徑集中於此（data / baseline / dts_generation / output）
├── m1_dts_parser/          M1  共用 Baseline DTS Parser（plan.md §6.2）
├── m2_validation_harness/  M2  Stage 1 Validation Harness（§5）
├── m3_target_resolution/   M3  Stage 2 Target Resolution（§6）
├── m4_patch_generation/    M4  Stage 3 Patch Generation（§7）→ output/generated/
├── m5_patch_validation/    M5  Stage 4 Patch Validation（§8）
├── m6_repair/              M6  Stage 5 Error-feedback Repair（§9）
└── m7_orchestrator/        M7  End-to-End 串接 + CLI（§10）
```

每個子套件的 `__init__.py` 寫了該 milestone 的「做什麼 / 進入點 / 狀態」。

## 資料流

```
output/plan/plan.csv ─► M2 ─► validated_plan_ir ─► M3 ─► resolution
                                                          │
data/.../baseline/dts ─► M1 (index) ──────────────────────┤
                                                          ▼
                                              M4 ─► output/generated/{*.dts,*.patch,*.json}
                                                          ▼
                                              M5 (dtc / checks) ─► validation_report.json
                                                          ▼
                                              M6 (repair loop, 失敗才跑)
                       全部由 M7 orchestrator 串接
```

## 慣例

- 路徑一律 `from patch_agent import config`，不要硬寫字串。
- 既有 `tools/derive_alias.py`、`tools/extract_board_data.py` 為資料抽取工具
  (M0 產物);`extract_board_data.py` 的 parser 是 M1 的可用雛形。
- 測試 golden cases 放 `tests/golden/`（見該目錄 README）。
- 目前所有 m*/ 皆為骨架(status: TODO),依 ROADMAP 順序實作:M1 → M2/M3 → M4 → M5 → M6 → M7。
