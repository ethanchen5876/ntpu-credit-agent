# 選課與畢業學分檢核 Agent

[期末專案 1.2.0](https://github.com/ethanchen5876/ntpu-credit-agent/tree/assignment-4-llm) · [資料來源](data/SOURCES.md) · [工具契約](documents/tools.md) · [測試索引](documents/evaluation.md)

從已修清單找出畢業缺額，保留已選班別後補齊指定學分。系統會檢核先修、週次與避排時段，只有通過獨立驗證的方案才顯示通過後的預估。所有計算與資料處理均在 Podman 中進行。**正式網頁、快速試排與 CLI 均要求本機 Qwen3-4B 推論。** 模型先判讀任務，再讀取工具觀察，決定執行哪個分析工具。服務中斷時會停止本輪並保留原條件。毋須 API 金鑰或校務帳密。另保留[原規則版](https://github.com/ethanchen5876/ntpu-credit-agent/tree/assignment-4)。

使用國立臺北大學資訊工程學系 114 入學課規及 **115-1 固定快照**（2026-11-19）。48 筆含資工系查詢結果 36 筆及通識 12 筆，含停開和待核班別。僅供規劃，正式認定、選課資格與名額以校方審查為準。請使用去識別資料。

## 系統需求、安裝與相依性

建議 x86_64 Ubuntu 24.04 或 Windows 搭配 WSL2 Ubuntu，主機 16 GB 記憶體、至少 6 GB 可用磁碟。模型使用 CPU，不需 GPU。需要 Bash、Git、Podman、瀏覽器，首次建置需存取 Docker Hub 與 PyPI。映像使用 Python 3.12 slim、Pydantic 2.11.7、Streamlit 1.48.1 及內建 SQLite。直接相依在 [requirements.txt](requirements.txt)，本次完整版本見 [environment.txt](experiments/results/environment.txt)。主機無須安裝 Python。首次下載模型與執行檔還需要連線至 Hugging Face 與 GitHub。

Windows 請在 PowerShell 執行 `wsl -d Ubuntu`，以下命令在 **Ubuntu 的 Bash** 執行。若尚未安裝 WSL，可用系統管理員 PowerShell 執行 `wsl --install -d Ubuntu`，依 Windows 提示重新開機並完成帳號設定。建議從 Linux 家目錄開始。已有專案者可直接在專案根目錄建置。

```bash
sudo apt-get update
sudo apt-get install -y git podman curl libgomp1 tar gzip
podman --version
git clone --branch assignment-4-llm --single-branch https://github.com/ethanchen5876/ntpu-credit-agent.git ntpu-llm
cd ntpu-llm
```

## 環境變數與設定

| 環境變數 | 映像預設值 | 說明 |
| --- | --- | --- |
| `MODEL_DIR` | `../llm-local` | 供主機端下載腳本使用，建議放在專案外 |
| `AGENT_DATA_DIR` | `/app/data` | 版本一致的 rules.json、snapshot.json、offerings.csv、catalog.csv 與 demo_transcript.csv，改用其他目錄時請唯讀掛載 |
| `AGENT_STATE_DB` | `/state/agent.sqlite3` | SQLite 執行摘要，命名卷可跨重新建立容器保留。命令加 `-e AGENT_STATE_DB=` 可停用 |

預設值可直接執行。會話中的修課清單與偏好留在記憶體，重設不會刪除已寫入的去識別摘要。下載的 Markdown、JSON 或 CSV 含個人輸入的課程與狀態，請自行保管。

## 建置、執行與預期輸出

在專案根目錄執行 `bash scripts/start.sh`。這會建置映像、下載或核驗模型、啟動兩個 Podman 容器，最後在網頁容器跑一次正式 CLI 範例。預期看到 `Qwen3-4B ready`、模型別名與 SHA-256、網頁網址及示範結果。下列為分步命令，擇一執行即可。若沿用舊容器且映像不同，腳本會停止，請先按下方升級說明處理。

```bash
podman build --layers -t localhost/ntpu-credit-agent:1.2-llm .
bash scripts/llm_server.sh
bash scripts/llm_ui.sh
```

第一次會下載 [Qwen 官方 Qwen3-4B Q4_K_M GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF)（Apache 2.0，約 2.50 GB）及 [llama.cpp b13263](https://github.com/ggml-org/llama.cpp/releases/tag/b13263)，比對 [SHA-256](scripts/llm_server.sh)。下載中斷可重跑，看到 `Qwen3-4B ready` 後啟動網頁。模型只聽共用網路內的 127.0.0.1:11435，主機只發佈網頁埠 8504。兩個容器的名稱和資料卷均與舊版分開。

開啟 [localhost:8504](http://localhost:8504)，示範模式不用準備資料。按「執行」後，主頁顯示通過驗證的 **18 學分**課表，「學分檢核」顯示目前 **40／132**，候選課都通過後預估 **58**。週課表顯示週一至週五，第 1 至 9 節與晚間，另列週末及未定時段。可展開班別明細查大綱，切換規章來源及執行追蹤。

| 試用方式 | 預期行為 |
| --- | --- |
| 展開「快速試排」，目標 20，保留 U3270，避開週五下午，按「依條件試排」 | 目標含保留的 3 學分，合計 20，預估 60。表單依本次全部欄位設定，空清單會清除舊限制 |
| 接著輸入「改成十六學分」 | 保留 U3270 與週五避排，總計 16，預估 56。文字追問只改指定條件 |
| 輸入「規劃 20 學分，保留 U2287、U3270」 | 回報 TIME_CONFLICT，保留原選擇，停止且不顯示預估。可輸入「清除保留班別」或重新指定整份清單 |
| 輸入「規劃 24 學分，保留 U2287，避開週一上午」 | 初稿 21，重排一次，通過 24 學分，預估 64。新避排清單取代舊清單 |
| 輸入「改成最多 15 學分」 | 示範大二下限為 16，回報 LIMIT_INCOMPATIBLE，撤下預估 |

一般文字支援「週五下午不要排課」、「避開週三上午，避開週五下午」、「清除避開時段」、「優先必修」、「不優先必修」、「規劃二十學分」、「16 至 20 學分」等句型。每個避排時段請各寫一次「避開」。確認結果下方的目標、條件版本、避排與保留班別。查特定班別可用「查詢開課 U3063」。保留或驗證班別請用一個英文字母加四位數的流水號。

```bash
podman logs ntpu-credit-agent-llm
podman stop ntpu-credit-agent-llm
podman start ntpu-credit-agent-llm
```

## 驗證模型參與決策

1. 網頁輸入「這學期我想修二十個學分，禮拜五下午要打工，幫我排課」，應為 20 學分並避開週五 12:00–18:00。追問「改成十六學分」保留時段。「規劃 20 學分，避開週五」或「20學分，禮拜五不要排課」都指定全天。
2. 展開「查看本機模型回覆與工具選擇」，對照 JSON 的 `language.receipts` 和 `trace`。第一輪 route 讀取本次問句及上次任務名稱，提出任務、目標、避排與保留候選。程式核對原文和表單、處理學分區間及明確指令。第二輪 review 只取得問句、工具選單及彙總觀察，從允許清單選擇工具。對照 `advice.tool` 與後續 `tool_call`。修課 CSV 不傳入模型。
3. 回覆必須符合 JSON Schema、Pydantic、模型別名、停止條件及權杖用量檢查。未通過輸入檢查可能有 0 次推論，歧義或資料錯誤可能在第一次後停止。正常結果與有衝突的課表均有 2 次。服務失敗時記錄嘗試次數與錯誤，撤回未完成的結果。沒有切換規則服務的開關。純規則類別只供對照測試。
4. 下載的模型版本及校驗值在 [模型腳本](scripts/llm_server.sh)。[模型呼叫](credit_agent/local_llm.py) 使用本機 llama.cpp、temperature 0、seed 42、單次 HTTP 逾時 25 秒，輸出預算分別為 144、48 tokens。[工具選擇](credit_agent/advice.py) 僅接受指定代號。請核對畫面採用的條件。

驗證服務確實需要模型時，可在不影響現有網頁的隔離容器執行以下命令。應結束於 `LLM_UNAVAILABLE`、退出碼 2，沒有課表或預估。

```bash
podman run --rm --network none localhost/ntpu-credit-agent:1.2-llm python -m credit_agent --demo --json
```

停止服務先停網頁，再停模型。恢復時先啟動模型，等就緒後再啟動網頁。若升級 1.1 系列，先確認 `podman ps -a` 所列舊版名稱且備份名稱可用，再執行下列命令。沿用命名卷。

```bash
podman stop ntpu-credit-agent-llm
podman rename ntpu-credit-agent-llm ntpu-credit-agent-llm-old
bash scripts/start.sh
```

## 操作與資料格式

1. 查校方規章或開課可直接提問。用示範紀錄試排時，側欄可保留預設學籍。
2. 查自己的學分或排課時，確認系所、入學年與就讀年級，再選「用課名登錄」或「上傳 CSV」。可在側欄補充外語、體育、程式能力與跨域認定狀態。
3. 選「用課名登錄」後，選學期及修課結果，搜尋課名並批次加入。系統帶入課號與學分，分數或認定代碼可逐門補充。同一門課在同一學期再次加入時會更新該筆紀錄。完成後可以下載修課 CSV，下次直接上傳。
4. 填入問題後按「執行」。可用「查 CPE 規章」、「我還缺哪些畢業要求？」、「查詢開課 U3063」、「規劃 115-1 課表，16 至 18 學分，避開週五下午」、「驗證 U2287、U3270」。
5. 下載結果後可用「清除本次會話」清理本次輸入。閒置逾 30 分鐘後，下一次介面操作會清除舊會話。

### 修課 CSV

```csv
course_id,term,credits,status,score,approval_ref
TU99U30004,114-1,3,passed,88,
TU01U30006,114-2,3,transfer_approved,,APR-DEMO1
TU01U30046,114-2,3,transfer_pending,,
```

必填欄位為 `course_id`、`term`、`credits`、`status`，最多 300 筆。學期使用民國學年，例如 `114-2`。狀態使用 `passed`、`failed`、`withdrawn`、`in_progress`、`planned`、`transfer_approved` 或 `transfer_pending`。含分數門檻的先修可提供 `score`。已核准等學分抵免以受認定的本校課號及去識別 `APR-…` 代碼表示。欄位限於範本內容。

### 開課 CSV

可選擇匯入同學期、最多 200 筆的開課 CSV。範本為 [offerings.csv](data/offerings.csv)。`section_id` 代表學期流水號，`course_id` 使用課程目錄的代碼，`class_name` 記載班別。

- `meetings` 格式為 `3@09:10-10:00@all;3@10:10-11:00@all`，星期 1 到 7，週次可用 `all`、`odd`、`even`、`1-8+10` 或 `?`。週次或時段待確認的班別會停在驗證。
- `prerequisites` 可用 `TU99U30004>=60;TU01U30046`，分號表示兩項皆須達成。只有課號時檢查通過或核准抵免。
- `permitted_years` 可填 `3;4`，留空代表未錄入年級限制。`review` 用於停開、特殊限修或採計對照未確認。使用內建課表可從班別表開啟校方大綱。

## 命令列與測試

先啟動本機模型再依序執行。測試使用獨立資料目錄，請避免平行送出推論請求。

```bash
podman run --rm --network container:ntpu-qwen-local localhost/ntpu-credit-agent:1.2-llm python -m credit_agent --demo
podman run --rm --network container:ntpu-qwen-local localhost/ntpu-credit-agent:1.2-llm \
  python -m credit_agent --demo -q "規劃 20 學分，保留 U3270" -q "改成十六學分" --json
bash scripts/verify.sh
bash scripts/language.sh
bash experiments/selection.sh
```

首個命令輸出示範 Markdown，第二個命令輸出同一會話兩輪 JSON。可加 `-v "$PWD/replay:/evidence"` 在映像名稱前，再於命令末尾加 `--out /evidence` 匯出兩種格式。CSV 需掛載後用 `--transcript` 或 `--offerings` 指定容器內路徑。更多參數見 `python -m credit_agent --help`。退出碼 0 成功、2 條件未通過或參數錯誤、3 寫檔失敗。

`verify.sh` 檢查單元、規則對照 A/T/E/S、模型離線、正式 CLI、9 輪真實 Streamlit 與重啟持久性。成功會看到 `PASS all checks`。`language.sh` 用相同 36 題逐題對照，`selection.sh` 另用 12 題檢查第二輪選擇。後兩者記錄實際分數，分數低不會中止。結果在 `replay/`。語意測試中斷可用 `bash scripts/language.sh --resume`，原始資料或程式變更請重跑。對照 [原始紀錄](experiments/results/) 與 [計分方式](documents/evaluation.md)。單獨執行工具層測試可用下列命令。

```bash
mkdir -p replay
podman run --rm --network none localhost/ntpu-credit-agent:1.2-llm python -m unittest discover -s tests -v
podman run --rm --network none -v "$PWD/replay:/evidence" localhost/ntpu-credit-agent:1.2-llm \
  python -m scripts.final_cases --out /evidence
```

### 核對儲存庫內的真實推論證據

```bash
podman run --rm --network none -v "$PWD/experiments:/app/experiments:ro" \
  localhost/ntpu-credit-agent:1.2-llm python experiments/check_evidence.py
```

預期規則對照 13/36、正式版 36/36、工具選擇 11/12（D11），最後顯示 `PASS evidence consistency 116 distinct inference receipts`。此命令核對既有檔案的程式雜湊、題目、識別碼、權杖數與工具呼叫，實際重跑推論請用前述三支測試腳本。D11 要求怎麼調整，模型選了衝堂原因，違規列表仍附修正辦法。36 題是開發回歸集，分數不代表未見問法的準確率。

### 選用的保留班別與學分交叉測試

此組分開評估 16 至 24 學分、三種保留設定、十一種避排設定。每組保留與避排條件開新會話，連續修改目標學分。以原始 CSV 獨立核對成功的課表，且要求互斥案例回報指定班別落在避排時段、沒有預估。

```bash
mkdir -p replay
podman run --rm --network none -e PYTHONPATH=/app -v "$PWD/experiments:/cases:ro" \
  localhost/ntpu-credit-agent:1.2-llm python /cases/sweep.py > replay/sweep.json
head -n 10 replay/sweep.json
```

預期有 279 張課表通過核對，另有 18 組須停止，failed 應等於 0。[交叉測試資料與實際輸出](experiments/results/sweep.json)

### 選用的跨版本實驗

期末版驗收可獨立執行。若要對照作業二的固定原版，請在同一目錄額外執行下列步驟。基準在 20 案中有 8 案初稿不足，應保留這些失敗作為比較。重跑的時間與執行編號會變動。

```bash
git clone --branch main --single-branch https://github.com/ethanchen5876/ntpu-credit-agent.git ../ntpu-a2-baseline
git -C ../ntpu-a2-baseline checkout --detach fa6e1834569934431835dc69b93c3019b41e8b83
podman build --layers -t localhost/ntpu-credit-agent:a2-baseline ../ntpu-a2-baseline
bash scripts/replay_experiment.sh
```

### 作業二與本機服務的實際課表比較

先完成上面的跨版本實驗及 `bash scripts/language.sh`。再執行 `bash experiments/outcomes.sh`。這會在隔離的作業二映像重跑相同問句，與 language.json 中兩組既有輸出比較。只取原標註為本學期可成功試排的 19 題。檢查每份實際課表的學分、避排、保留班別及班別資格，不比對不同版本的內部偏好欄位。原版通過 2 題，期末規則對照 6 題，本機模型版 19 題。這是刻意收錄口語與修正需求的開發樣本。[評分程式](experiments/schedule_outcomes.py) · [逐案輸入與結果](experiments/results/outcomes.json)

## 除錯建議

| 狀況 | 處理 |
| --- | --- |
| Windows 命令、掛載路徑或換行錯誤 | 在 Ubuntu Bash 重新 clone 並進入含 Containerfile 的目錄，避免直接在 PowerShell 執行 Bash 變數與換行符 |
| 模型啟動失敗或 LLM_UNAVAILABLE | 用 `podman ps -a` 確認 ntpu-qwen-local，檢查可用記憶體、磁碟與 libgomp1。初次載入請等候健康檢查。用 `podman logs ntpu-qwen-local` 檢查啟動錯誤，確認網頁使用 --network container:ntpu-qwen-local |
| 下載中斷或 SHA 不符 | 確認下載來源與檔案完整性。中斷的 .part 可續傳。驗證失敗時保留異常檔另行比對，改用空白 MODEL_DIR 重取 |
| 建置失敗 | 用 `podman info` 檢查環境，確認可下載 Python 基底與 PyPI 套件，再執行 `podman build --no-cache -t localhost/ntpu-credit-agent:1.2-llm .` |
| 埠或名稱已使用 | 用 `podman ps -a` 查看，原容器可直接 start，另一份可改用不同名稱、卷及 8504:8501 |
| 網頁尚未開啟 | 稍候幾秒後檢查 `podman logs ntpu-credit-agent-llm` 及 [健康檢查](http://localhost:8504/_stcore/health)，預期 ok |
| 課規不符、學期未收錄 | 核對資工系、114 入學及 115-1。其他版本需另建完整課規與開課資料 |
| UNKNOWN_COURSE 或 CSV_FIELDS | 下載範本及課號對照，用永久課號，不填姓名、學號，另存 UTF-8 |
| 不符合預期或草案未通過 | 讀取條件摘要、違規碼與排除原因，核對先修與避排。指定精確目標可用快速試排 |
| SQLite 摘要無法寫入 | 確認命名卷可寫，或以空 AGENT_STATE_DB 停用摘要，學分結果仍可下載 |
