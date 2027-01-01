# #483｜Formal Explore 重訂提案：確定性取證與診斷、降低重複執行成本

狀態：Explore 修正版 R2（Change unset），供 #483 記錄與評估。不是已採納 Change、設計、實作、正式 Work 執行或發布。原提案的未定架構選項及過時的驗收矩陣退回，不以既有候選為預設解答。

## Why｜問題與需求

Human 原始問題：大量可確定、可重複的 GitHub 操作及結果處理占用 Agent 判斷、上下文、時間及 API 成本；重複解讀工具錯誤甚至重做已完成操作。目標是由可重用、版本化、可測試的程式承擔機械工作，將有意義的語意、資格與授權判斷交還既有責任方。允許失敗且可恢復，並保持確定性結果與不確定性可辨識。

R2 後已有 native Reader、Writer、語意 qualification 及 executable chooser，原提案假設工具能力空缺已過時。現行實際缺口：
- 精確部署源碼確認：原生讀取可有限退避，但 `_text` 272–291 丟棄分類及 retry outcome；`_native` 305–308、`issue` 423–427、`manual_wake` 98–112 逐層失去歸因或只回 incomplete，host 650–662 返回 WakeResult。外層呼叫方無法完整辨認操作、目標、錯誤類別及 retry 結果。
- 寫入結果能保留 mutation response、已觀察效果與 UNKNOWN，但 recovery observation 的讀取缺失可能無法歸因，例外路徑亦可能失去已可辨識的錯誤分類；`scheduled_agent_effects.py` 575–596 pre-entry exception 將原因收斂為 UNKNOWN，599–644 observation exception 失去已知 error_kind 及 read-specific cause。不能因缺失證據而推定無效果。
- 上述為精確部署源碼確認的缺陷，不是已觀察到實際 Dot 失敗重現、HTTP metadata 暴露或真實寫入故障。
- 是否及在哪些實際工作仍由 Agent 重複取證／解析，以及能否降低完整工作總成本，尚未有等效工作量的資料。不能以單一 GET 或程式存在聲稱已改善。

## Outcomes｜擬定範圍與可驗收結果

1. 對已證明的有用機械工作，重用現有 owner，由確定性程式完成必要取證、結果驗證與整理；保留目標身分、完整性、證據來源及不確定性。正確性以實際既有 consumer 與適用語意契約為準，不新增第二套資格判斷。
2. 所有既有可捕捉結果須以一致可理解的語意提供 exact operation／target、context 適用的身分與證據完整性、實際效果、retry 是否已處理／耗盡及原因；區分成功、合法 absence/refusal、held、incomplete/unknown 等既有適用語意，不把各 semantic result 強制套入單一全域 envelope。保留可觀察且可取得的原始 HTTP body、Retry-After、rate limit headers、Request ID、操作類型等診斷，傳回前遮蔽憑證及敏感資訊。區分限流、暫時性、權限／保護與未知；缺少資訊即 UNKNOWN，不把 403 一律永久失敗。無法捕捉的 bootstrap／平台終止等情形須由既有邊界如實呈現（不虛構已取得的結果或診斷）；不得以無回傳假定成功或可重做。
3. 每項合法 logical operation 僅由既有一個技術 retry owner 負責，具有有限嘗試次數與有限總時間預算（包括退避等待）；安全讀取有限退避。Agent 對每項已授權 logical operation 呼叫一次，不在外層自行 retry、重新解析 raw error、變更參數試誤或改用瀏覽器。技術 retry 與既有合法後續 workflow recovery／continuation 不同；保留後者，不新增狀態或授權。不得重複取得未失效的 exact immutable evidence；可恢復的暫時錯誤不阻塞無關工作。在平台可支援範圍內自主接續。必要的 current mutable facts 仍須 fresh。寫入錯誤先判實際效果，再確認當前適用授權，只能執行已證實仍缺少的合法效果。已完成效果保留、未知不盲重送；確定拒絕／合法 absence 或 fallback 不因其他讀取錯誤一律降為 UNKNOWN。維持現有 retry/effect 責任，不引入新狀態。
4. 對同一代表性完整有用工作，證明不必要的 LLM 操作與解析確實減少，且符合現行成本要求，非僅將成本移至其他 caller、Reviewer、CI 或維護。區分 logical operations、實際 API attempts／retry／writes、等待及執行時間、model/context（可觀察者）、驗證及生命週期成本。使用同等版本／輸入／環境／語意結果的可比對照；缺失值記 UNKNOWN，不以猜測宣稱改善。

## Non-goals｜不變責任

- 不指定 JavaScript 或 Python，不要求 Python 直接呼叫 Connector；不以新增 Tool Layer、repo-hosted Skill scripts、bridge、dispatcher、adapter package、全域結果 envelope、framework、retry state 或 gate 為需求。
- 只使用現有 native GitHub Connector、受支援的暫時 host execution；不新增憑證、服務或直接 API，不用瀏覽器替代。
- 現行 chooser、Role/Skill、qualification、NativeWorkWriter、授權、normal lifecycle / manual-first cutover 均不改義。正常工作仍由既有 canonical entry 與 owner 負責實際驗收，不能以本案的只讀實驗代替；亦不能把重建完整 normal-host callback 當成本案的人工新增前置條件。
- 不做全域 selector 性能重構、所有 Issue 盤點或重新驗證已取得的有效證據；只針對實際殘餘問題。關聯工作不因本案擴增依賴。

## Feasibility｜可行性與未決問題

已證明：現行 native Connector 在同一暫時 program cell 可取得 exact commit，程式驗證身分後派生並讀取 exact tree（2 GET、0 writes；沒有 LLM 決定中間 tree）。原 Issue 亦有歷史等價實驗；這只是能力證據，不代表已選架構。又有 exact deployed Reader 單一 Issue 的 Dot manual/scheduled 語意等價證據（各 1 GET/0 writes），不重做此固定單 GET probe。

未證明：通用受支援 callback binding、載入精確版本的 existing canonical owner 並執行代表性工作、兩入口完整結果與實際成本差異。診斷傳遞缺口有當前源碼證據；既有候選及測試僅為探索資料，不等於已決定修復範圍或發布。

尚需有限評估：原始必要範圍保留，不因 R2 已有程式而默認完成或刪除。下表是以精確 cca7b50d 部署源碼所建立的 current-owner REUSE 初判，非全 repo 盤點、交付或 NO-DELTA 結論。依既有可用證據及目前 consumer 判定實際差距；不複製已存在的 owner。每族在 Explore 收斂時記 REUSE（現有責任）、NO-DELTA（已充分證明要求與適用範圍滿足）、CONSOLIDATE（已有重複責任有證據）、或有根據之 ADD（真正缺少且屬現有責任，不等於新增工具層）；未具證據則 UNKNOWN，不刪除原要求。若舊表示法已退場，列現行等價語意及其來源；只有明確證據支持已無當前 obligation 者才可保留歷史而不重做。

| 原始 evidence family / 必要範圍 | 現行責任與目前裁定 |
|---|---|
| Issue／PR／labels | REUSE：native Reader 及 qualification；wake.py 272–360、415–427。Issue #492 固定 GET 已驗證，不重做；不等於完整工作已證明。 |
| paginated comments、時間及 provenance | REUSE：wake.py 334–363、596–597 分頁完整性與 identity；native_lead_work.py 57–145 時間、raw events/app provenance 與資格化。仍需計入完整 Issue + paginated comments 代表性唯讀驗收。 |
| REVIEW_RESULT／exact full PR HEAD | REUSE：native_review_work.py 286–339、520 起、880–948 的 typed review 及 exact SHA qualification；採現行語意等價資料及 exact full HEAD 的取證驗證；不重建舊 regex，不新增正式 review record。 |
| CI／run／job／artifact | REUSE：native_github_facts.py 182–284 exact attempt/job 完整性、native_review_work.py 880–948 current quality；逐族核對當前 artifact obligation（若舊 carrier artifact 只屬歷史，以 canonical owner／current evidence 證明無當前 obligation；未知不直接刪 scope）。 |
| dispatch evidence | REUSE：workflow_dispatch.py 950 起與 agents/AGENTS.md 9–16、24–35 的唯一 chooser；舊 dispatch/carrier 資料為歷史，不恢復舊 ingress 或另建 selector；確認現行等價 evidence，毋須在本唯讀驗收執行 Action。 |
| retry／postcondition | REUSE：wake.py 49–81、89–112、272–291；scheduled_agent_effects.py 115–124、575–644；確定差距為診斷、結果完整性、錯誤歸因等，保留既有 actual effect reconciliation、fresh authority、合法 absent/refusal/fallback 與 partial effects。CONSOLIDATE／ADD 或 NO-DELTA 須以具體 consumer 與證據判定。 |

最低代表性用途為 Issue + 完整 paginated comments（含時間、來源及必要 identity）以及 REVIEW_RESULT 的現行 typed review 等價語意 + exact full PR HEAD（含資格與證據完整性但不新寫 review）。可由一個完整實際唯讀工作同時涵蓋或以兩個必要切片完成；已充分驗證的語意及相同入口證據可重用，不機械重跑。選仍有當前 caller 的合法工作，核對當前 executable owner、受支援實際調用、完整結果與成本；不用一次掃完整 repository，也不以未證實的單項例子取代最低要求。若必要能力暫無受支援路徑，就記未驗證，現有 lifecycle 的 host 缺口由既有 owner 承擔，不擴張其他工作的阻塞。不要因實驗可行或既有候選已投入成本而預選設計。

## Acceptance｜正式交付判準（非新 gate）

- 依上述 family map 與最低代表性用途，使用未有足夠證據的必要切片，以同一精確版本、同一實際有用機械工作和等價輸入，在真實 Dot manual 與 Dot Scheduled Task 各完成可重複且 lawful 的原生取證與結構化結果；比對 evidence、identity、完整性與結果語意，包括完整分頁、exact full PR HEAD 與 typed review evidence；對已等價證明者列精確引用與適用性即可，不重演。唯讀驗收不需要執行正式 Action 或新增真實 mutation 實驗；不得由兩端各自即興重新撰寫程式充當可重用實作。須證明實際被調用的是相同可辨識、可測試的 executable owner。
- 由適用現有 canonical owner 的確定性測試與真實兩入口證據結合，覆蓋單一技術 retry owner、有限次數及總時間、Agent 單次 logical invocation（無外層 retry/reparse/參數試誤／瀏覽器替代）、bounded transient read/retry、denied/protection、unknown/exhausted、malformed/incomplete；核對所有 catchable 結果的 exact operation/target、證據完整性、retry handling/exhaustion/reason 及已遮蔽原始診斷；bootstrap／不可捕捉終止只以既有邊界真實回報；寫入的 confirmed/refused/unknown、已完成效果、合法 fallback、無盲目 replay 以現行 writer seam 的受控測試核對。真實工具未暴露的 failure metadata 保留 UNKNOWN，不刻意造成服務限流或對真實資源做故障寫入。
- 比較上列完整工作及等效成本；既有正常 lifecycle 的適用發布驗收仍須完成，但其未完成不是本 Explore 的人工擴張前置。
- 殘餘需修改者循既有採納、獨立審查、適用 hosted checks、發布與實際使用讀回；各 family 的 scope disposition 和現有證據適用性須可追溯；若證明所有實際殘餘要求已由現有 owner 完成且雙入口實證成立，才可 NO-DELTA 退場。現在尚未具備完成／退場證據。


## 修正來源（不構成採納）

原始修訂草案 [Library](https://chatgpt.com/library?file_id=libfile_5daa532ca5808191aa98e6acd41897c0)；[來源與處置](https://chatgpt.com/library?file_id=libfile_19dc3433ee448191bf8aa1831c8f0fd6)、[原始獨立重評](https://chatgpt.com/library?file_id=libfile_7212ee7ac6b08191b0435eb47ace32e2)、[精確部署 archive](https://chatgpt.com/library?file_id=libfile_981e903c64f8819199473e61438baeef)。上列行號以該 archive、commit `cca7b50d1e3e07033d7100a0eaa16ca868f8bb8e` 為準；不以候選或工作目錄取代部署基線。兩項獨立審查 REVISE findings 僅修正 Human invariant 6–7 與最低驗收及各 family 原始必要範圍；不改採納狀態、增加工具執行機制、正式 work 或新 gate。本輪未執行測試或 GitHub mutation。
