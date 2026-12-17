# 驗收指令與資料索引

先在專案根目錄依 [README](../README.md) 建置。執行 `bash scripts/verify.sh` 需要期末版與本機模型兩個容器環境。各測試組有重疊情境，請分開判讀，勿合併為不重複的樣本總數。

| 測試組 | 輸入與判準 | 留存的執行資料 |
| --- | --- | --- |
| 可行課表 19 題 | [跨版本評分](../experiments/schedule_outcomes.py) | [原版、規則對照與本機模型版](../experiments/results/outcomes.json) |
| 正式服務 | [CLI 核對](../scripts/live_check.py) | [模型及 SHA](../experiments/results/model.txt)、[示範](../experiments/results/demo.json)、[重排](../experiments/results/replan.json)、[衝堂](../experiments/results/conflict.json)、[隔離](../experiments/results/offline.json) |
| 工具選擇 D01-D12 | [固定問句與預期代號](../experiments/selection.py) | [逐題實際工具與推論](../experiments/results/selection.json) |
| 口語 L01-L36 | [原始題目與標註](../experiments/language_cases.json)、[比較器](../experiments/language.py) | [兩模式逐題輸出](../experiments/results/language.json)、[真實網頁測試](../experiments/results/ui.jsonl) |
| 期末 T01-T24 | [輸入、構造方式與預期值](../scripts/final_cases.py) | [各案輸入、預期、實際、結果與逐輪追蹤](../experiments/results/final.json) |
| 延伸 S001-S297 | [交叉測試程式](../experiments/sweep.py) | [目標、實際課表與逐案檢查](../experiments/results/sweep.json) |
| 作業二 A01-A10 | [原始回歸案例](../scripts/run_cases.py) | [各案與錯誤碼](../experiments/results/legacy.json) |
| 排課對照 E01-E20 | [資料集](../experiments/cases.json) 與 [獨立評分器](../experiments/run_cases.py) | [基準](../experiments/results/baseline.json)、[期末](../experiments/results/enhanced.json)、[配對](../experiments/results/comparison.json) |
| 單元與 Streamlit | [測試程式](../tests/) | [逐項紀錄](../experiments/results/unittest.txt) |
| 部署及重啟 | [暫用容器與卷](../scripts/check_restart.sh) | [重啟紀錄](../experiments/results/restart.txt)、[執行環境](../experiments/results/environment.txt) |

L 組使用 `bash scripts/language.sh`。D 組使用 `bash experiments/selection.sh`，每題新會話，核對任務、工具代號及實際工具呼叫。試排題還檢查學分，衝堂題須阻擋且無預估。D 組人工設定偏好答案，其他可行建議仍可能判為不符。兩組都使用本機服務，A/T/E/S 用 RuleBaseline 隔離驗證工具層。

## 期末案例判讀

T01-T20 沿用原規劃的檢核題目。T21-T24 加測實際使用時的中英文數字、帶學期的完整問句、保留班別與引用查詢。T21-T23 共用一個 Session，其中 T23 含兩輪。其他案例按腳本重新建立會話。T02、T03、T04、T05、T06、T07、T08、T11-T13、T17、T19、T20 等使用合成、增補或故意錯誤的資料，其中 T04、T07、T20 只修改測試中的規則副本。T15 與 T16 同樣使用真實班別，分別要求保留可行班別與互斥班別。

每列 `expected` 和 `actual` 的欄位順序見同一 ID 的 `record` 呼叫。所有輪次都要符合本機執行、至多一次重排及失敗時不提供預估等限制。遇到缺資料或互斥時，正確攔截也屬於符合預期。延遲是各輪 Agent.run 內部計時，不含啟動、初始化、頁面、匯出或落盤。p50 取中位數，p95 取排序後第 ceil(0.95 × n) 筆。超過單工具 1 秒、p95 30 秒或單次 60 秒，腳本會回傳非零狀態。

## 交叉測試

S001-S297 是額外的參數化驗證。使用相同示範履歷，在每次新會話中指定不保留、保留 U3270 或保留 U2287，再選擇不避排或任一平日的上午或下午。每組連續要求 16 至 24 學分。目標共 9 種，保留設定 3 種，時段設定 11 種。兩個可保留的班別都在週三上午，因此預先指定 18 組為互斥案例。其他 279 組要求實際排出精確學分，並透過獨立評分器從 CSV 重算。每案的 failed_checks 為空陣列表示所有檢查通過。這批組合只反映固定學籍與快照，彼此也非獨立抽樣。執行方式見 README。

## 排課對照

作業二基準是已評閱的 `main` 快照 `fa6e1834569934431835dc69b93c3019b41e8b83`。兩版使用相同的國立臺北大學資工系 114 入學課規、115-1 開課快照、學籍設定、修課資料、案例檔及評分程式。比對程式逐項檢查兩版輸入雜湊。[校方資料來源](../data/SOURCES.md)

## 固定測試集

- E01 至 E14 使用官方快照。修課紀錄使用去識別示範資料，E14 故意使用缺欄資料。案例包括可重排候選、原有可行草案、追問狀態、驗證及規章查詢。
- E15 至 E20 使用合成班別、時段與條件，並沿用課程目錄的永久課號與學分。涵蓋選到占用多段時間的班別、同課換班、交錯週次、相鄰時段、互斥及候選不足。
- 對已知可行的 11 案，測試集列出可行班別組合作為對照證據。評分程式另讀原始課表與修課資料，核對組合的學分、時段、週次、重複課程與相關修課限制。[案例與期望](../experiments/cases.json)

## 指標

| 指標 | 定義 |
| --- | --- |
| 符合預期 | 分母為 20 案。逐案核對結果狀態與學分、條件、拒絕原因或規章引用等期望 |
| 已知可行試排成功率 | 在附可行班別組合的 11 案中，可行且所有期望檢查通過的比例 |
| 可行課表的硬限制 | 分母為該版本標示可行的課表數。以測試程式獨立核對輸入與輸出 |
| 延遲 | 各案最後一輪 `Agent.run` 的中位數與第 95 百分位，採單次配對量測及最近名次法計算 p95 |
| 模型與重排次數 | 20 案最後一輪的模型呼叫及重排總數，另追蹤每案最大重排數 |

每案開新會話。指定追問的案例先跑示範首輪，再量測本輪。作業二使用原版的本機模式，期末版以本機 Python Agent Logic 完成。同一支程式以 `--network none` 在同一台 Windows 的 WSL2 Ubuntu 依序測量兩版。延遲包含匯入、工具決策及結果組裝，排除容器啟動及頁面渲染。這組案例刻意納入初稿學分不足的情境，結果適用於本次固定測試集。

## 重現與證據

請按 README 建置兩個映像並執行同一支重跑指令。`baseline.json` 與 `enhanced.json` 逐案保存期望、輸入雜湊、判定、班別與完整工具追蹤。`comparison.json` 彙整指標與每案差異。原始時間是這次執行的量測值。[執行方式](../README.md) · [基準結果](../experiments/results/baseline.json) · [改進結果](../experiments/results/enhanced.json) · [比較結果](../experiments/results/comparison.json) · [環境](../experiments/results/environment.txt)

## 本機語意測試的判讀

每題兩次使用全新會話及同一份去識別示範資料。rules 使用相同版本的規則入口，hybrid 確認本機服務真實回覆後才存檔。這是涵蓋已知難題的開發測試集，調整解析器後曾重跑。不能當作獨立盲測。兩者差異包括語意模型與後處理。

- intent_ok 比對最終任務，無法辨識或必須重述的指定錯誤歸入 clarify。
- constraints_ok 限 21 題當學期試排，要求目標、避開時段及保留班別完全相同。其他題存 null。
- passed 還須核對結果。試排檢查實得學分、可行及預估。查課比對流水號。稽核核對 40 學分。規章查詢核對 GEN-DIM。拒絕案例核對錯誤、無預估或不更新狀態。
- 語意測試的計時包含 Agent.run 內的本機推論。未含服務啟動。測試資料與程式雜湊有變動時需整組重測。其餘 T、E、A、S 檢查及基本網頁測試走規則路徑。模擬服務錯誤的單元測試與實際推論分開。
