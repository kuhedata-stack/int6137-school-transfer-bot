# INT6137 香港中小學插班學位查詢機器人 — MVP 可行性驗證報告

**驗證日期**：2026-11-14（Asia/Hong_Kong）
**性質**：可行性驗證（feasibility spike），非系統開發
**結論**：**有條件通過（Conditional GO）** — 數據源真實可用、監測方法可合規落地、內容可自動抽取；但必須修正 3 個域名、排除/降級 1 站、接受「日期缺失率 83%」這一產品事實並調整產品定位。

---

## 0. 給決策者的三句話

1. **數據源通過**：教育局（EDB）開放數據 3,496 間學校、33 個中英雙語欄位、含官網 URL，`data.gov.hk` 條款明確允許**商業使用**（需標明來源）。中小學（不含特殊學校）中 **1,143 間**有可用官網，覆蓋 18 區。
2. **監測通過但需守則**：10 校實測 **9 校可安全定期監測**（無一站 blocked），但 **0 校屬「完全無限制」**；1 校（MPS）robots 明寫 `Disallow: /`、1 校（CKY）被 Cloudflare 擋死。必須自建「自定義 UA + 每日 ≤4 次 + ≥2s 間隔 + 尊重 robots」的守則層。
3. **抽取通過但重定義**：純 regex 對「日期」僅 8.3% 命中，根因是 **83% 頁面本身不寫截止日期**，不是解析失敗。產品必須支援 `OPEN_START / TBA / 常設頁` 三種非日期狀態，並用 LLM 做語義欄位化 + 原文回驗。

---

## 1. 逐步驗證結果（通過／失敗／阻礙／替代）

### 步驟 1：EDB 開放學校數據 — 可用欄位與授權

**結果：通過（PASS）**

| 項目 | 實測證據 |
|---|---|
| 數據集存在 | `data.gov.hk` CKAN API `organization_show?id=hk-edb` 返回 10 個 EDB 數據集，其中 `hk-edb-schinfo-school-location-and-information`（學校位置及資料，19 個資源） |
| 下載通道 | 直連 EDB：`https://www.edb.gov.hk/attachment/en/student-parents/sch-info/sch-search/sch-location-info/SCH_LOC_EDB.{csv,json,xlsx}` 三者均 HTTP 200（CSV 1.9MB / JSON 4.3MB / XLSX 816KB） |
| 官方 API 通道 | CSDI WFS 可用：`portal.csdi.gov.hk/.../MapServer/WFSServer?request=GetFeature&typename=csdi:AIDED_SES&outputFormat=geojson` → HTTP 200，返回 GeoJSON（附 `LastUpdate` 欄位） |
| 記錄數 | 3,496 間 |
| 欄位 | 33 個中英雙語欄位：學校編號、中英文名稱、中英文地址、經緯度、東北坐標、就讀學生性別、授課時間、**分區**、資助種類、學校類型、**聯絡電話**、傳真、**網頁（官網 URL）**、宗教 |
| 更新頻率 | 官方標示 `Monthly` |
| 授權 | `data.gov.hk` 使用條款原文：*"You are allowed to browse, download, distribute, reproduce, hyperlink to, and print the Data for both **commercial and non-commercial purposes** on a free-of-charge basis"* — 條件為標明來源、承認政府知識產權、作出彌償 |

**阻礙與數據品質陷阱（必須在 ETL 處理）**

| 陷阱 | 實測數字 | 處理 |
|---|---|---|
| 官網欄位空值 | `N.A.` 180 筆、`0` 28 筆（純字串 "0"，非數字） | 標記 `website_missing`，不可導出 `http://0` |
| 非學校級別記錄 | 幼稚園 1,204 + 幼園暨幼兒中心 933 | 以 `SCHOOL LEVEL IN ('PRIMARY','SECONDARY')` 過濾 |
| 重複官網 | 650 個域名被多間學校共用（辦學團體總站，如 `poleungkuk.org.hk` 29 次、`hkrchs.edu.hk` 38 次） | 需「學校→公告頁」二級映射，不能把團體總站當公告源 |
| 官網 URL 陳舊／錯誤 | 見步驟 3：3/10 抽樣域名出錯（2 個 NXDOMAIN、1 個指向別校） | 必須做「域名身份校驗 + 糾錯層」 |
| 協議分佈 | 2,660 個 `http://`、628 個 `https://` | 需 TLS 容錯與 http 回退 |
| 網站欄位含路徑 | 部分為 `https://lsths.edu.hk/tc/index.php` 形式 | 需 URL 正規化 |

**替代方案**：若 `data.gov.hk` 不可用，EDB 官網分區學校名冊（`edb.gov.hk/tc/student-parents/sch-info/sch-search/schlist-by-district/`）可作人工兜底，但為 JS/表格頁、無結構化 API，成本更高。**結論：以 CSV/JSON 為主源，CSDI WFS 作空間與更新時間的二次校驗源。**

---

### 步驟 2：選定 10 所真實學校

**結果：通過（PASS），但原始輸入網址 3 個有誤 — 已全部更正**

| # | 學校 | 級別 | 更正後官網 | 域名校驗 |
|---|---|---|---|---|
| 1 | 拔萃男書院附屬小學 | PRIMARY | `www.dbspd.edu.hk` | ⚠️ 原 `dbsps.edu.hk` = **NXDOMAIN** |
| 2 | 喇沙小學 | PRIMARY | `www.la-salle.edu.hk` | ⚠️ 原 `lasalleprimary.edu.hk` = **NXDOMAIN** |
| 3 | 瑪利曼小學 | PRIMARY | `www.mps.edu.hk` | ✅ |
| 4 | 聖保羅男女中學 | SECONDARY | `www.spcc.edu.hk` | ✅ |
| 5 | 香港華仁書院 | SECONDARY | `web.wahyan.edu.hk`（meta refresh） | ✅ |
| 6 | 英皇書院 | SECONDARY | `www.kings.edu.hk` | ✅ |
| 7 | 嘉諾撒聖瑪利書院 | SECONDARY | `smcc.hk` | ⚠️ 原 `smcc.edu.hk` 回 200 但是**別校**（聖公會聖馬利亞堂莫慶堯中學） |
| 8 | 保良局蔡繼有學校 | PRIMARY+SEC | `www.cky.edu.hk` | ✅ |
| 9 | 滙基書院（東九龍） | SECONDARY | `www.uccke.edu.hk` | ✅ |
| 10 | 中華基金中學 | SECONDARY | `www.cfss.edu.hk` | ✅ |

**這一步本身就是 MVP 的關鍵發現**：EDB 數據中的官網 URL 不可直接信任，**30% 抽樣錯誤率**（含 1 個「同名不同校」的靜默錯誤 —— 比 NXDOMAIN 危險得多，會讓機器人把 A 校公告當 B 校發佈）。必須建 **域名身份校驗層**（比對學校中英文名與頁面 `<title>`／`og:site_name`，不一致即告警，不靜默採用）。

---

### 步驟 3：逐校檢查條款、robots.txt、公告獲取方式、自動監測許可

**結果：通過（PASS）— 9/10 可監測，0 blocked**

| # | 學校 | robots 原文要點 | ToS 判定 | 公告獲取方式 | 監測結論 |
|---|---|---|---|---|---|
| 1 | 拔萃男書院附屬小學 | 空檔案 0 bytes → 實質無規則 | silent | `/g2-6-admission` 小二至小六插班頁，static HTML | ok_with_caution |
| 2 | 喇沙小學 | `/robots.txt` 302 → 根目錄（實質不存在） | silent | `subpage.php?cat=2&sub_cat_id=16`，P2-6 入學時段表 | ok_with_caution |
| 3 | 瑪利曼小學 | ⚠️ `User-agent: Googlebot / Allow: /` + `User-agent: * / Disallow: /` | silent | `news_detail.php?yr=&m=&id=` 帶日期參數的公告詳情頁 | ok_with_caution（**需 robots 決策**） |
| 4 | 聖保羅男女中學 | 404（不存在） | silent | `/admissions/local-admissions/secondary/f2-f5`（Rolling + End-of-term） | **ok（唯一無限制站）** |
| 5 | 香港華仁書院 | 逐個封鎖 30+ 知名爬蟲；`Googlebot` 段 `Disallow: /admissions/`；**無 `User-agent: *` 段** | none_found | `web.wahyan.edu.hk/admissions/`（WordPress + Yoast sitemap） | ok_with_caution |
| 6 | 英皇書院 | Drupal 預設，不擋 `/en/admission` | permissive（EDB） | 插班細則**僅 PDF** | ok_with_caution（pdf_only） |
| 7 | 嘉諾撒聖瑪利書院 | 404（不存在） | silent | `template?series=14`，F.2-F.4 插班（2026-11-16 截止） | ok_with_caution |
| 8 | 保良局蔡繼有學校 | `Allow: /` + Content-Signal | silent | ⚠️ **全部路徑 403 Cloudflare Managed Challenge**（`cf-mitigated: challenge`） | **risky** |
| 9 | 滙基書院（東九龍） | WordPress，僅 `Disallow: /wp-admin/` | ⚠️ **restrictive**：「personal and non-commercial use only」 | `/admission/admission-s-1/`（2027-28 中一，至 2027-01-04） | ok_with_caution |
| 10 | 中華基金中學 | 404（不存在） | ⚠️ **restrictive**：「not impose unreasonable or disproportionately large load」 | `news.php?wid=56&cid=5` + 插班 PDF（6 頁） | ok_with_caution |

**統計**：robots 存在 6／不存在 4；ToS silent 6／restrictive 2／permissive 1／none_found 1；取頁 static 8／pdf_only 1／unknown 1。

**必須處理的三個合規硬點**

1. **MPS `Disallow: /`** — 這是十站中唯一真正封禁非 Googlebot 的規則。三選一：(a) 尊重 robots，**不抓 MPS**，以其 PDF 直連 + EDB 電話兜底；(b) 抓但標註「依 robots 例外，僅讀公告頁，≥2s 間隔」；(c) 走 Google 索引／快取。**建議 (a) 作為默認**，產品文案明示覆蓋範圍。
2. **UCCKE / CFSS 版權限制** — UCCKE「personal and non-commercial use only」若產品涉商業化，需**只顯示摘要 + 原文連結導流**（不全文轉載、不作二次發佈），或取得書面許可。CFSS「不合理負載」→ 以低頻率即可滿足。
3. **華仁 robots 無 `User-agent: *`** — 嚴格解讀：本 robot 不在任何列舉名單內，套用「未列明即可抓」的通行慣例；但 `Googlebot` 段封 `/admissions/` 顯示站方認為該區不宜索引，故仍應低頻。

---

### 步驟 4：判斷哪些頁面可安全、合規地定期監測

**結果：通過（PASS）— 需分層守則，非二元判斷**

| 分級 | 數量 | 頁面 | 守則 |
|---|---|---|---|
| **A 級（綠）** | 1 | SPCC | 每日 1 次，正常 UA |
| **B 級（黃）** | 6 | DBSPD、La Salle、華仁、英皇、SMCC、CFSS | 每站每日 ≤2 次、≥2s 間隔、自定義 UA 表明身份與聯絡 |
| **C 級（橙）** | 2 | MPS（robots `Disallow: /`）、UCCKE（非商業限制） | 每日 ≤1 次；MPS 預設跳過或僅官方公告路徑；UCCKE 僅摘要 |
| **D 級（紅）** | 1 | CKY（Cloudflare 403） | 不直連；走 Google 索引／站方 sitemap 快取／人工 |

**強制性監測守則（MVP 必須內建，非可選）**

- 自定義 `User-Agent: INT6137Bot/0.1 (+https://[PRODUCT_URL]; contact:[EMAIL])` — 可被站方識別與聯絡
- 每站每日請求上限（A≤1 / B≤2 / C≤1），全域 ≥2s 同域間隔
- **每次抓取前重取 robots.txt（帶 24h 快取），robots 一變立即停**
- 只抓公告／入學相關路徑，不抓全站
- 遵守 `Retry-After`、對 429/503 指數退避
- 抓取只看 `Last-Modified`／`ETag`，未變則不重解析（省算力亦減負載）

**3.1 步：TLS 與傳輸層障礙（實測到的真實阻塞）**

| 障礙 | 證據 | 影響與處理 |
|---|---|---|
| TLS handshake 失敗 | `curl` exit code **35**（SSL connect error）於 `www.dbsps.edu.hk`、`www.spcc.edu.hk`（間歇）；`--tlsv1.2 --ciphers DEFAULT@SECLEVEL=1` 亦無效 | 需**重試機制 + 舊版 TLS 相容客戶端**；SPCC 為間歇性，靠重試可解 |
| 憑證 SAN 不匹配 | 喇沙後端 `lsps.creasant.dev` 憑證不對應該主機名 | 需 allow-list 或降級驗證（僅限該域），並記錄 |
| 純 HTTP 回退 | `http://www.dbsps.edu.hk` → 502；`http://` 版本的 SPCC 導回 https | http 首跳後轉 https，不可假設 http 可用 |
| Meta refresh 跳轉 | `wahyan.edu.hk` 僅 379 bytes，meta refresh → `web.wahyan.edu.hk` | 需解析 meta refresh 並跟隨（非 3xx） |
| 同內容多 URL | SMCC `template?series=14` 兩 URL 返回相同內容 | 需內容 diff／canonical 去重，否則重複告警 |

**規模測算（可執行）**：1,143 間有官網站，假設每站 1 請求/日、平均 2s、8 併發 + 2s 禮貌間隔 → **約 10 分鐘/日完成全量**，出口流量約 **164MB/日**。**成本極低，證明全量監測在工程上完全可行。**

---

### 步驟 5：公告內容抽取測試

**結果：通過（PASS）— 但需重定義產品承諾**

獨立樣本 12 個頁面／附件（7 間學校，與步驟 3 的 10 校不重疊，避免自我驗證偏差）：

| 欄位 | 純 regex 命中 | 判定 |
|---|---|---|
| 來源連結 | 12/12 = **100%** | 爬蟲天然產出 |
| 申請方式與所需文件 | 8/12 = 66.7% | regex 可用；「費用」句式不固定為最難子欄位 |
| 聯繫方式 | 7/12 = 58.3% | 假陽性嚴重（`2026-2027`、`2025-2026` 被誤當電話） |
| 申請年級 | 4/12 = 33.3% | 8 個頁面文字上就沒有年級 |
| 申請／截止日期 | 1/12 = **8.3%** | 唯一真實弱項 |
| 公告發佈日期 | 1/12 = 8.3% | 多數頁面無發佈日期 |

**關鍵定性發現（決定產品形態）**

- **日期缺失是內容問題，不是解析問題**：10/12 頁面根本不寫截止日期；4 個 PDF 全部 0 日期。大量使用「即日起接受申請」「現已接受申請」「於學校辦公時間內」「學校按實際情況個別通知」等**開放式窗口**。
  → 產品必須輸出 `OPEN_START`／`TBA`／`EVERGREEN`，**不能硬塞一個假日期**。
- 若按「有寫就抽得到」計，年級 4/4、日期 1/1 = **100%**；但對用戶真正重要的是「83% 學校公告頁不含截止日期」—— 這是**產品定位風險，必須在 MVP 範圍內明示**。
- **PDF 不阻塞**：4 個 PDF 全部有文字層（471–1,211 字），`pypdf` 直抽，**零掃描件、無需 OCR**。
- **JS 不阻塞**：12 個樣本無整頁 JS 渲染（僅 CKY 因 Cloudflare 而非 JS 而失敗）。
- **真正障礙是「二跳」**：8/12 樣本內容藏在附件／second-hop 連結（smps、mengtak 為純導航清單頁，本身 0 命中）；`rainbow` 報名導向 `forms.gle` 外部連結。→ 必須實作**兩跳抓取 + 附件解析**。
- **日期回退鏈可行**：PDF `creationDate`（`D:20260921155155+08'00'`）→ HTTP `Last-Modified`（`Mon, 21 Sep 2026 07:53:56 GMT`，與列表日期 `21/09/2026` 完全吻合）→ `first_seen`。
- **學年陷阱已實證**：PLKSHS 同頁有三個年份概念（publish 2026-09-21／學年 2026-27／**下學期入學 2027**）。用「申請年 +1」推算會錯整年。校驗規則應為「截止日須落在 school_year 區間內，否則報錯」。
- **聯繫方式可用 EDB 數據兜底**：58.3% 的抽取值可透過 EDB CSV 的 `TELEPHONE`／`中文地址` 補至接近 100% — **這正是步驟 1 數據源的直接價值**。

**抽取結論**：`regex 打底（抓段/聯絡/URL）+ LLM 語義欄位化（年級/日期/方式）+ 原文 substring 回驗 + 日期 certainty 標籤（exact / ambiguous-DDMM / open-start / tba / none）`。單頁 343–2,170 字，可整頁入上下文，**無需 chunking**。

---

### 步驟 6：數據庫、AI 查詢與監測工作流的實現難度

**結果：通過（PASS）— 全為已知成熟技術，無未知風險**

| 子系統 | 難度 | 依據與設計要點 | 風險 |
|---|---|---|---|
| 學校主數據 ETL | **低** | CSV/JSON 直取，33 欄位明確，月更；需處理 N.A./"0"/重複域名/URL 正規化 | 域名陳舊（30% 錯誤率）→ 需身份校驗層 |
| 監測工作流 | **中低** | 1,143 站、約 10 分鐘/日、164MB/日；需 UA 池、robots 快取、ETag/Last-Modified 差分、退避、分級頻率 | TLS 失敗、Cloudflare 403、meta refresh、二跳 |
| 內容抽取 | **中** | regex 打底 + LLM 欄位化 + 原文回驗；PDF 文字層可用 | 日期缺失 83%、假陽性電話、學年跨年 |
| 數據庫 | **低** | 關聯式即可：schools／school_domains／announcements／announcement_fields／crawl_log／robots_snapshot／tos_record／extraction_audit。需 `first_seen`、`last_changed`、`certainty`、`raw_text`、`source_url` 全留痕 | 版本化與審計要求（合規需要） |
| AI 查詢 | **中** | RAG 於公告語料 + 結構化過濾（年級/區/校網/日期）；**必須引用來源連結與抓取時間**，無命中時回 `TBA/EVERGREEN` 而非編造 | 用戶期望「有確切截止日」與現實 83% 衝突 |
| 合規審計層 | **中** | 每站 robots／ToS 快照留檔、抓取日誌、來源標註、EDB 歸屬聲明 | 商業使用需處理 UCCKE 類限制 |

**無需 self-host 模型**：可用 API 模型做抽取與問答，成本可控（單頁 ≤2,170 字）。

---

### 步驟 7：通過／失敗證據、阻礙、替代方案總表

| # | 項目 | 判定 | 證據 | 阻礙 | 替代方案 |
|---|---|---|---|---|---|
| 1 | EDB 開放數據 | **PASS** | 3,496 筆／33 欄位／CSV+JSON+XLSX+CSDI WFS 均 200；條款明許商業使用 | 180 筆 `N.A.`、28 筆 `"0"`、650 個共用域名 | CSDI WFS 二次校驗；分區名冊人工兜底 |
| 2 | 選定 10 校 | **PASS（含糾錯）** | 10 校全部定位成功 | **3/10 原始域名錯誤**，含 1 個「同名不同校」靜默錯誤 | 域名身份校驗層（比對 title／og:site_name） |
| 3 | 條款／robots／監測許可 | **PASS** | robots 原文、ToS 原文逐字落盤於 `evidence/sites/<id>/` | MPS `Disallow: /`；UCCKE 非商業限制；CFSS 負載條款 | MPS 跳過或僅官方公告路徑；UCCKE 僅摘要導流；全域低頻 |
| 4 | 可安全監測頁面 | **PASS（分層）** | 9/10 可監測、0 blocked；全量 1,143 站約 10 分鐘/日 | TLS 失敗（exit 35）、Cloudflare 403、meta refresh、SAN 不匹配 | 重試+舊協商客戶端；CKY 走索引快取；meta refresh 解析；allow-list |
| 5 | 內容抽取 | **PASS（重定義）** | 12 樣本：URL 100%、方式 66.7%、聯絡 58.3%、年級 33.3%、日期 8.3%；4 PDF 全有文字層 | **83% 頁面無截止日期**；二跳佔 8/12；電話假陽性 | LLM 欄位化 + `OPEN_START/TBA` 狀態 + EDB 電話兜底 + 原文回驗 |
| 6 | 技術實現難度 | **PASS** | 全為成熟技術；規模測算 10 分鐘/日、164MB/日 | 無未知技術風險 | — |

---

## 2. 對正式開發範圍的建議（基於本次證據）

**必須先做（否則產品失信）**
1. 域名身份校驗與糾錯層 — 否則會發錯校公告（比不發更糟）
2. 抽取結果必附來源連結 + 抓取時間 + 原文片段
3. 日期狀態化：`exact / ambiguous-DDMM / open_start / tba / evergreen / none`，**永不捏造**
4. robots 每次抓前重取並快取 24h；分級頻率；自定義 UA 帶聯絡方式
5. 合規留痕：robots/ToS 快照、抓取日誌、EDB 歸屬聲明

**MVP 首批覆蓋建議**
- 以「有明確插班公告頁 + A/B 級監測許可」的學校為第一批（本次 10 校中約 6–7 校符合）
- 明確標示「本站僅覆蓋 N 間學校，其餘請查官網」 — 誠實優於假完整
- 排除或降級：CKY（Cloudflare）、MPS（robots）、以及 650 個共用團體域名的學校

**Before 全面開發仍需驗證（本次未覆蓋）**
- 樣本僅 10 校，需擴大到 **50–100 校**驗證「二跳率／PDF-only 率／Cloudflare 率」的真實分佈
- 需驗證**旺季負載**：插班公告集中於 5–7 月與 11–1 月，屆時變更率高於本次測試期
- LLM 抽取的**準確率與成本**尚未量化（本次只驗證 regex，LLM 效果為架構建議）
- AI 問答的幻覺率需在真實公告語料上評估

---

## 3. 產出物索引

| 檔案 | 內容 |
|---|---|
| [SCH_LOC_EDB.csv](evidence/SCH_LOC_EDB.csv) / [.json](evidence/SCH_LOC_EDB.json) / [.xlsx](evidence/SCH_LOC_EDB.xlsx) | EDB 學校主數據原件（3,496 筆） |
| [edb_schinfo.json](evidence/edb_schinfo.json) / [edb_org.json](evidence/edb_org.json) | data.gov.hk 數據集元數據與 EDB 數據集清單 |
| [csdi_aided_sec.geojson](evidence/csdi_aided_sec.geojson) / [csdi_caps.xml](evidence/csdi_caps.xml) | CSDI WFS API 實測返回與能力文檔 |
| [data_gov_hk_terms.html](evidence/terms/data_gov_hk_terms.html) | 使用條款原文（商業使用授權依據） |
| [audit.json](evidence/sites/audit.json) | 10 校逐校稽核機器可讀結果（robots/ToS/監測判定） |
| [audit_notes.md](evidence/sites/audit_notes.md) | 10 校稽核中文總表 + 逐字引文 |
| `evidence/sites/<id>/` | 各站首頁／入學頁／robots.txt／ToS 原始證據（4.6MB） |
| [extraction_report.json](evidence/extraction/extraction_report.json) | 12 樣本逐頁抽取結果 |
| [extraction_summary.md](evidence/extraction/extraction_summary.md) | 抽取成功率、日期正規化規則、學年陷阱 |
| [date_norm_test.py](evidence/extraction/date_norm_test.py) / [date_norm_result.json](evidence/extraction/date_norm_result.json) | 15 條日期字串正規化實測 |
| [extract_fields.py](evidence/extraction/extract_fields.py) / [build_report.py](evidence/extraction/build_report.py) | 可重跑抽取腳本 |
| `evidence/extraction/raw/` | 22 個真實 HTML/PDF 原件 |
| [edb_circular_index.html](evidence/edb_circular_index.html) | EDB 通函索引（發現為 ASP.NET postback，無乾淨 API） |

---

## 4. 附註：一條被否決的數據通道

**EDB 通函（Circular）通道未採用**：`applications.edb.gov.hk/circular/circular.aspx?langno=2` 返回 200，但公告列表由 **ASP.NET WebForms postback** 動態載入，HTML 首屏不含任何 `EDBC*.pdf` 引用，需模擬 `__VIEWSTATE` 提交才能取列表。PDF 直連本身可用（`EDBC26001E.pdf` → 200, 143KB），但**列舉機制脆弱且非 API**。故不以通函作主通道，僅作補充（通函為政策層，非逐校插班學位信息）。

---

**最終判定：有條件 GO。** 數據源與監測方法均已用真實證據證明可用且可合規落地；內容抽取的技術障礙為零，真實障礙是「83% 學校不寫截止日期」這一內容現實 —— 產品必須圍繞此現實設計，而非假設學校會給出整齊的日期。
