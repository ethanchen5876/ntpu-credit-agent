# 自動試排工作流與工具契約

本機 Python Agent Logic 依輸入與會話狀態選擇工作流，根據驗證結果決定是否重排。執行追蹤保留 `llm_calls` 欄位，作業三固定記為 0。

使用者輸入 → 確認學籍及課規 → 匯入與檢核修課資料 → 篩選開課 → 產生初稿 → 獨立驗證 → 決定輸出或重排。

自動試排的初稿只出現 `CREDIT_MIN` 時，Agent 使用原先篩選的班別及同一份使用者條件，最多呼叫一次 `replan_schedule`。找到新組合後，Agent 再呼叫 `validate_schedule`，只對通過的方案計算畢業學分預估。已通過的初稿、手動指定班別的驗證、相互矛盾的負荷限制和資料錯誤依既有流程處理。

| 工具 | 輸入 | 輸出與處理 |
| --- | --- | --- |
| `match_rules`、`lookup_rules` | 學籍、問題與規章版本 | 課規適用結果、規則 ID、條文及來源。課規不符時回 `RULESET_MISMATCH` |
| `import_transcript`、`audit_credits` | 修課 CSV、課程目錄、課規 | 標準化紀錄、已採計學分、必修缺額、待確認認定。資料有誤時回具體原因 |
| `import_offerings`、`find_offerings` | 學期班別快照、先修、年級、避排條件 | 可用班別與排除原因。異常班別資料停止匯入 |
| `draft_schedule` | 可用班別、缺額、學分條件 | 依作業二排序產生初稿，回傳班別與跳過原因 |
| `validate_schedule` | 流水號、全部班別、學籍及偏好 | 可行性、總學分、時段與違規原因。驗證通過才允許提供預估 |
| `replan_schedule` | 同一批可用班別、缺額、課規、上下限 | 搜尋替代班別。依時間重疊、同永久課號、學分限制及節點上限剪枝，記錄搜尋結果 |
| Markdown／JSON 匯出 | 本次檢核與追蹤結果 | 本機下載或 CLI 寫檔，JSON 供逐步核對 |

`replans` 表示重排呼叫次數，至多為 1。`replanning` 含觸發原因、初稿及新草案班別、初稿學分、搜尋節點數與上限。`recovered` 表示替代草案經驗證通過。`search_exhausted`、`node_limit` 與 `validation_failed` 分別表示已搜尋可用組合、達到預算或替代草案仍未通過。遇到這些情況，系統保留可供檢查的原因並停止。
