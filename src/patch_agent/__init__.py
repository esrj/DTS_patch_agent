"""DTS Patch Agent — implementation package.

Pipeline (see ROADMAP.md / plan.md):
    m1_dts_parser        shared Baseline DTS parser/index   (M1)
    m2_validation_harness Stage 1: validation harness        (M2)
    m3_target_resolution  Stage 2: target resolution         (M3)
    m4_patch_generation   Stage 3: patch generation          (M4)
    m5_patch_validation   Stage 4: patch validation          (M5)
    m6_repair             Stage 5: error-feedback repair      (M6)
    m7_orchestrator       end-to-end orchestration + CLI     (M7)

All filesystem paths are centralized in patch_agent.config.
"""
