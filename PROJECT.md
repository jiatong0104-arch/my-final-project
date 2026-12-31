# 燭光家教網（原名良師配、放心家教）PROJECT.md

> 給 Claude（和自己）看的精簡專案說明。開新對話時先讀這份，再只讀要改的檔案。
> 功能清單、網址、資料表、啟動方式的完整說明在 `README.md`，這裡不重複。
> 最後更新：2026-12-30

## 一句話

**正式名稱（2026-12-18 定案）：放心家教｜放心學 放心教 家教媒合網**（程式內部名稱暫不改）


家教媒合平台：學生搜尋老師、送邀請，或刊登案件讓老師應徵；媒合成立後雙方才看得到聯絡方式，可以聊天。起點是 Python 全端開發（Django）期中作業，期中已報告完，現在考慮正式上線並收費。

## 技術

- Django 6.1、Python 3.13、套件用 `uv` 管理（`uv run manage.py ...`）
- django-allauth：信箱或手機號碼登入
- 前端：Django template + Tailwind（CDN 設定在 `apps/core/static/core/js/tailwind-config.js`）+ 少量原生 JS
- 資料庫：開發用 SQLite；`dj-database-url` 已裝，正式環境走環境變數
- 設定分 `config/settings/base.py / dev.py / prod.py`，金鑰放 `.env`（範本 `.env.example`）

## App 分工

| App | 負責 | 主要 Model |
|---|---|---|
| core | 首頁、共用版型、錯誤頁、學生／老師模式、上傳檔案工具 | （無） |
| accounts | 註冊、登入、手機號碼 | User（自訂）、StudentProfile |
| tutors | 老師檔案、搜尋列表、身分認證、老師動態、`seed_demo` | Subject、TutorProfile、VerificationRequest、TutorPost |
| matching | 邀請流程、學生案件與應徵、評價、聊天室 | MatchRequest、StudentCase、CaseApplication、Review、Message |
| forum | 公開討論區（發問、解題、檢舉） | Question、Answer、Report、Exam |

## 已定案的設計決定（改之前先想清楚）

- 不分身分：每個帳號都能找老師，建立老師檔案就同時是老師；模式存在 session，只影響畫面不影響權限
- 老師接受邀請前，雙方看不到彼此聯絡方式
- 會改資料的動作一律 POST；GET 只讀
- 只能動自己的資料，別人操作一律回 404
- 上傳分公開 `media/` 與私密 `private_media/`；私密檔只能經權限檢查的 View 讀取，證件審核完即刪
- 聊天室用 fetch 每 3 秒輪詢（沒用 WebSocket）
- 登入失敗分開提示「信箱或手機號碼未註冊」／「密碼錯誤」（與註冊頁顯示「已被使用」一致，接受帳號可被試出的取捨；上線前考慮加登入次數限制）

### 學生刊登案件（2026-11-07 定案）

- 媒合有兩個入口：學生主動邀請老師（MatchRequest），或學生刊登案件、老師應徵（StudentCase → CaseApplication）
- 案件欄位：科目、學習階段、需求說明、希望時段、每小時預算區間、上課方式、地區（線上可不填）
- 案件列表與內容所有人都能看（不用登入）；要有老師檔案才能應徵，每位老師對同一案件只能應徵一次
- 學生從應徵者挑選，可以挑多位；每挑一位就建立一筆「已接受」的 MatchRequest，聯絡方式、聊天室、評價都沿用原流程
- 案件不會自動關閉，由學生手動關閉；關閉後不能再應徵，已成立的媒合不受影響
- 學生聯絡方式不出現在案件頁，只有被選上的老師在「我的媒合」看得到
- 程式結構照課堂範例：模板在 `apps/<app>/templates/<app>/`，靜態檔在 `apps/<app>/static/<app>/`

### 命名規則（2026-11-03 定案）

- **資料與後端一律用 `tutor`**：App、Model、Form、View、Admin、欄位、`related_name`、網址、模板、測試、`seed_demo`
  - 例：`TutorProfile`、`TutorProfileForm`、`TutorProfileCreateView`、`match.tutor`、`user.tutor_profile`
- **只有「學生模式／老師模式」這組畫面名稱用 `teacher`**，和 `student` 成對：
  - `apps/core/modes.py` 的 `TEACHER`、`is_teacher_mode`、`to_teacher` 等
  - Tailwind 主題色 `text-teacher`、`bg-teacher-light`（對應 `text-student`）
- 規則一句話：**資料用 tutor，畫面模式用 student / teacher**
- 其他：App 小寫複數；Model 單數大寫駝峰；欄位與 `related_name` 小寫底線；同一個概念只用一個英文字
- 中文顯示文字（`verbose_name`、畫面上的「老師」）不受影響

### 個人資料結構（2026-11-03 定案，已實作）

```
User（自訂 User model，吸收原本 UserProfile 的欄位）
 │  id、email、密碼、顯示名稱、手機、聯絡方式（沒有 username）
 ├─ TutorProfile（當老師才有，一對一）
 └─ StudentProfile（送過邀請才有，一對一）
```

| User 欄位 | 用途 | 規則 |
|---|---|---|
| id | 後台辨識使用者 | 自動產生；後台顯示成「#12 王小明」 |
| email | 登入 | 註冊必填、不可重複 |
| phone | 登入、通知、交易聯繫 | 註冊必填、不可重複、只收台灣手機格式；簡訊驗證等接金流前再開 |
| display_name | 畫面顯示 | 註冊必填、可重複、可修改 |
| contact_info | 媒合成功後給對方 | 可空白 |

- 刪除 username：登入只用信箱或手機，畫面一律顯示 `display_name`，不再有「顯示名稱空白就用 username」的備用寫法
- 註冊時一次填完信箱、手機、顯示名稱，不做事後「補填資料」流程（例外：以後開放 Google 登入時，第一次登入要補填手機）
- 自訂 User model 取代內建 User，`UserProfile` 的欄位併入 User，之後刪除 `UserProfile`（上線前做：重置所有 migration、重建資料庫，資料用 `seed_demo` 重建）
- 兩個身分檔案都掛在 User 底下；每個帳號註冊時就有完整的基本資料，不會有「有帳號沒資料」的情況
- 聯絡方式只存一份（User 上）：刪除 `TutorProfile.contact_info` 與 `MatchRequest.student_contact`，需要時讀 `match.student.contact_info` / `tutor.user.contact_info`
- 原則：共用資料只存一處，其他地方用關聯去讀，不複製。只有「需要保留當時的值」才複製（例如 `VerificationRequest.education_snapshot`、之後每堂課的價格）
- 表單可以「帶入」User 上已填的資料、存回 User，讓使用者不用重複填，但資料庫裡仍只有一份

### 品牌名稱（2026-12-18 定案，12/26 改名）

- 對外名稱：**燭光家教網**；標語：**點亮一個人，再一起照亮世界**（程式內部名稱、資料夾、App 名、網域都不用改）
- 名字的意思：用自己小小的力氣點亮身邊的人，被點亮的人再去點亮下一個，最後照亮世界（是「傳遞」，不是老師燃燒自己）
- 首頁標題：燭光家教網｜找家教、刊登家教案件的媒合平台（標題不堆疊關鍵字，每一頁負責一種搜尋）
- 品牌承諾是「放心」：網站上要看得到支撐它的功能（身分認證、試教影片），首頁優先展示這些

### 期末＝上線前置（2026-12-18 定案）

- 期末報告 12/21（一）下午交，佔總成績 70%：上台 40、物件存儲 10、Celery 5、Celery Beat 5、快取 10、報告 1~20、架構複雜度 1~10
- 目標：直接做到可上架的完整度，小細節之後修
- 週一前：commit → WhiteNoise → Redis 快取＋Ajax 列表 → Celery＋Beat → 網域＋Cloudflare Tunnel → R2 → Resend 通知信 → 簡報；上台用正式網址（筆電經 Tunnel 對外）
- 12/22 之後：Docker Compose＋Postgres（同時重置 migration）→ Google 登入 → VPS（Linode 2GB、東京／大阪，先用最小可行方案試水溫）→ GitHub Actions
- 12/19 改：希望網站不用開筆電也能連，VPS 提前到週一前做；做法是 Linode 2GB（Ubuntu 24.04）＋Docker Compose（web=gunicorn、worker、beat、redis、cloudflared），Tunnel 跑在 VPS 上不用開 port（VPS 用新的 Tunnel，路由 → `http://web:8000`）；資料庫先沿用 SQLite（存在 VPS 的 `data/`），之後再換 Postgres；筆電 Tunnel `fangxin-laptop` 留作備案
  - 部署檔已寫好：`Dockerfile`、`docker-compose.yml`、`.dockerignore`；`.env` 另加 `CLOUDFLARE_TUNNEL_TOKEN`（VPS 上才用）
- 資料表結構修改一律在改用 Postgres 之前做完

### 信任機制修改（2026-12-18 定案）

- ~~評價~~（12/25 移除，見下方）：媒合後雙方確認「已上第一堂課」才開放評價（防止開分身灌水）；Celery Beat 每天提醒上課後 3 天還沒評價的人。週一前做
- 試教影片：TutorProfile 加專屬試教影片欄位，放個人頁最上方；列表卡片顯示徽章、可篩選「有試教影片」；檔案存 R2。週一前做
- 教學風格標籤：老師可選多個，列表可篩選。週一前做（12/18 改）
  - 12/19 改版：改成教學個性 4 種（嚴格督促型、鼓勵引導型、快樂學習型、耐心陪伴型），每位老師最多 2 個；之後可在後台改名、新增（migration tutors 0004）
- 家長／學生帳號：成年老師可直接私訊未成年學生、家長看不到，上架前必須決定規則（註冊選身分、家長可看聊天紀錄等），需先討論

### 12/19 新增功能（已定案、已實作）

- 註冊信箱驗證：ACCOUNT_EMAIL_VERIFICATION = "mandatory"，點驗證連結才能登入（手機登入也一樣）；之前的帳號由 migration accounts 0003 直接標記已驗證；信件與頁面中文化（templates/account/）
- 影片審核：試教影片上傳後「審核中」，管理員在後台通過才公開（頭貼、照片不審）；通過或退回都寄信通知老師（apps/tutors/moderation.py）；換新影片要重審；之前上傳的影片直接視為已上架（migration tutors 0005）
  - 後台獨立入口「師資 → 影片審核」（`/admin/tutors/videoreview/`，代理模型 VideoReview，migration 0006）：所有影片集中一頁、直接播放、按鈕通過或退回（退回原因寫進通知信）
  - 12/25 改：審核完的影片也留在這一頁，可切換全部／待審核／已上架／未通過；已上架的可以「下架」，未通過的可以重新上架或「永久刪除」
  - 12/25 定案：試教影片退回或下架後，老師有 7 天可以申訴（TRIAL_VIDEO_APPEAL_DAYS，migration 0008），通知信會寫期限
    - 申訴在老師個人頁送出（每次退回限一次），不用回信；後台影片頁會排最前面並顯示申訴內容
    - 沒申訴：Beat 每小時 30 分檢查，過期就刪除影片檔、說明與退回原因（apps/tutors/tasks.py），老師可以重新上傳
    - 有申訴：暫停自動刪除，等管理員按「通過並上架」或「永久刪除」，兩種都會寄信告訴老師結果
    - 12/25 之前就退回的影片沒有退回時間，不會自動刪除，要手動處理
    - 舊的影片動態沒有申訴與自動刪除，永久刪除時整則動態一起刪
- 影片只放試教影片（12/19 改）：每位老師 1 部試教影片＋影片說明（trial_video_caption，300 字，migration 0007）；影片或說明有更動都重審，可以只改說明不重傳
- 動態只能放文字和照片，不能放影片；全部動態加起來最多 2 張照片（MAX_POST_IMAGES 在 tutors/forms.py），額滿要刪舊的才能再傳；之前的影片動態保留
- 檔案大小（12/25 後以下方「影片上傳」為準）：R2 免費 10 GB，超過每 GB 每月 US$0.015、對外流量不收費；之後可考慮影片降到 30 MB 或接轉檔服務
- 首頁最下方「先看老師怎麼上課」：最新 6 部審核通過的試教影片
- 聊天室快速訊息：還沒有任何訊息時，學生、老師各 4 個開場白，點了直接送出（QUICK_REPLIES 在 matching/views.py）
- 正式試教確認（TrialLesson，migration matching 0004）：雙方都能發起，填上課學科、日期時間、上課方式或地點、試教費用（可 0）；對方同意後置頂在聊天室並寄信；同時只能一筆待回覆，發起人可取消；每個動作在聊天室留一則訊息
- 心跳改每小時；寄信工作跳過 @demo.tw 示範帳號（避免退信傷害寄信網域）

### 12/25–12/26 改版（已定案、已實作）

- **移除評價系統**：評分、評語、提醒信、「已上第一堂課」按鈕都拿掉；Review 資料表與舊資料保留，但網站上沒有任何地方會用到
- **老師排序預設「推薦」**：有上架試教影片 → 學歷已認證 → 最新加入（RECOMMENDED_ORDER 在 tutors/models.py）
- **老師頭貼**：選填、不審核，縮到 512px 並清掉拍攝資訊（migration 0009）；沒上傳就顯示名字第一個字；12/28 起選好照片後可以拖曳、縮放裁切（tutors/js/avatar_crop.js，在瀏覽器裁成 512×512 再送出）
- **後台通知信**：新影片或改說明、影片申訴、學歷認證申請、新老師加入 → 寄給所有最高權限管理員（notify_admins 在 matching/notifications.py）
- **後台使用者列表**：顯示註冊時間、最後登入
- **影片上傳**（apps/tutors/trial_video.py，migration 0010）：區塊標題「上課十分鐘」，最長 10 分鐘、原始檔最大 2 GB
  - 瀏覽器用簽名網址直接傳到 R2 `private/tutors/trial_raw/`（bucket 要設 CORS：允許正式網域 PUT），不受 Cloudflare 單次 100 MB 限制
  - `video` 服務用 ffmpeg 壓成最高 720p，完成才換掉舊影片並進入審核，原始檔刪除；失敗寄信告訴老師；壓完最大約 120 MB
- **地區**：22 縣市、368 鄉鎮市區（apps/tutors/districts.py，migration tutors 0011–0013、matching 0005）
  - 老師：主要上課縣市＋可面授地區（可跨縣市、最多 80 個；能面授必填，純線上不用）；學生案件：縣市＋選填區
- **搜尋引擎（SEO）**：
  - 地區頁面 `/tutors/area/<縣市>/<區或科目>/<科目>/`、`/tutors/subject/<科目>/`（apps/tutors/areas.py）；有哪些頁面由開放接案的老師決定，沒有老師的不收錄；區＋科目至少 2 位老師才收錄
  - `/sitemap.xml`、`/robots.txt`、「想當家教」介紹頁 `/teach/`；每頁有自己的標題與簡介
  - 不讓收錄：帶篩選條件的列表、個別學生案件（保護學生隱私）、停止接案的老師
- **聯絡信箱**：zhuguang.tutor@gmail.com（settings 的 SUPPORT_EMAIL）；顯示在頁尾「幫助」和每封信最下面（apps/core/emails.py），使用者直接回覆通知信也會寄到這裡
- **示範帳號（@demo.tw）**：保留，當一般帳號處理，不要刪除、隱藏或另外排除；密碼不寫在 repo，seed_demo 只能在開發模式執行

### 12/28 補充留言（已實作）

- 邀請還在「等待回覆」時，學生可以在「我的媒合」單方面補充文字留言（MatchSupplementView）：每筆邀請最多 5 則（SUPPLEMENT_LIMIT）、每則 500 字，不能傳圖
- 留言存在原本的 Message 表（沒有新 migration）；老師在邀請卡片上看得到，每則都會寄信通知；老師不能回傳，只能接受或婉拒
- 接受後補充留言自動成為聊天室最前面的訊息；婉拒或取消後不能再補充，留言保留在卡片上
- 接受前聯絡方式照樣隱藏；留言內容沒有自動擋電話或 LINE，只有提示文字

### 12/28 婉拒試教要選原因（已實作，migration matching 0006）

- 老師和學生（家長）婉拒試教時要從選單選一個原因，兩邊選項不同（TUTOR_DECLINE_REASONS、STUDENT_DECLINE_REASONS 在 matching/models.py），另外可寫 200 字補充；選「其他」必填
- 原因會出現在聊天室訊息和通知信；選「不方便說明」就不顯示原因；後台「試教確認」可以依原因篩選
- 聊天室輪詢比對試教區塊時先忽略 CSRF token，否則每 3 秒重畫會清掉正在填的內容

### 12/28 婉拒邀請原因、應徵補充留言（已實作，migration matching 0007）

- 老師婉拒「家教邀請」也要選原因（MatchRequest.DeclineReason），「其他」必填；補充說明存在 tutor_reply；學生在卡片和通知信看得到，選「不方便說明」不顯示原因
- 老師應徵案件後、學生挑選前可以補充留言（ApplicationSupplement）：一樣 5 則、500 字，寄信通知學生；被選上時搬進聊天室；案件關閉或已選上就不能再補充

### 12/28 老師教材（已實作，migration tutors 0014）

- 老師檔案表單最下面（建立、編輯都有）上傳自己做的教材：PDF、docx、pptx、txt，每份 15 MB、一次 5 份、每位老師 20 份；檔名就是標題；檢查內容和副檔名相符、不收含巨集的檔案
- 不用審核，上傳後直接公開在老師主頁，並寄信通知管理員，有問題到後台「老師教材」刪除；清單所有人看得到，登入才能下載
- 正式環境下載會轉到 R2 簽名網址（core/files.py 的 download_response），檔案不經過主機

### 12/28 討論區（已實作，app `forum`，網址 /forum/）

- 所有人都能看，登入才能發問、留言；題目有標題、科目（選填）、文字、圖片（文字和圖片至少一個），留言可放文字和圖片
- 只能刪自己的
- 不標示老師或學生，也不連到老師檔案，大家的顯示方式都一樣
- 發問可以勾選匿名（migration forum 0002）：題目和發問者自己在該題的留言都不顯示名稱，只有後台看得到是誰；留言解題的人不能匿名
- 不先審核：新題目和檢舉會寄信給管理員，在後台「討論區」刪除；有人解題會寄信給發問者
- 每人 24 小時最多 10 題、50 則留言（views.py 的 DAILY_QUESTIONS、DAILY_ANSWERS）
- 搜尋引擎只收錄有人解題的題目
- 導覽列加「討論區」，螢幕寬度 1024px 以下改用選單按鈕

### 12/28 多科案件、試教可換科目、影片改名（已實作，migration matching 0008、tutors 0015）

- 刊登案件可以選 1–5 科：第一科存 `subject`，其他存 `extra_subjects`，程式裡要全部的科目用 `all_subjects`、顯示用 `subjects_label`；用任何一科篩選都找得到，教其中任何一科的老師都會收到新案件通知
- 從多科案件成立的媒合，主要科目用「這位老師有教的那一科」
- 試教邀請的科目選單分三組：這次媒合的科目、老師也有教的科目、其他科目；預設是媒合的科目
- 使用者看得到的「試教影片」一律改叫「上課十分鐘」影片（程式內部名稱仍是 trial_video）；「試教」只用來指約試教課

### 12/30 後台對話紀錄（已實作，migration matching 0009）

- 後台「對話紀錄」可以看所有聊天室與邀請補充留言（含圖片）：只有最高權限管理員能看，只能看、不能改；看了不會變成已讀
- 每次打開一段對話都自動記在「對話查看紀錄」（ConversationAccess），後台不能刪改
- 聊天室和補充留言下方都有告知：為了處理糾紛和安全問題，管理員可能會查看；隱私權政策（待做）也要寫

### 12/30 歷屆試題題庫（已實作，migration forum 0003–0004，網址 /forum/exams/）

- 討論區分成「大家的問題」和「歷屆試題」；題庫照「考試 → 科目 → 年度」排（學生一科一科練），分會考、學測、分科測驗，已建好 111–115 年共 92 份考卷（108 課綱）；分科的數學乙從 114 年才有
- **題庫頁**（/forum/exams/<考試>/<科目>/，views.LibraryView）：左邊選考試和科目，右邊上面篩選（年份、題型、難度、練習狀態）、下面直接列出題目，點進去才看解題討論；/forum/exams/ 會直接帶到第一個有題目的科目
  - 題型和難度不存資料庫，從題目文字（exam_layout.py）和通過率算；難度：通過率 70% 以上簡單、45% 以上中等、其他困難
  - 文章和問題中間畫一條線：題組切在選項前的最後一段，國文單題切在最後的問句；同一頁的題組文章只顯示一次
  - **直接點選項作答**（PracticeView、exam_answer.js）：列表頁和題目頁都可以，不換頁；沒登入點選項會先去登入，再回到同一題
  - 答錯顯示「？% 考生也做了同樣的選擇」，不公布答案、可以再選；比例在 cap_choices.json（111–115 年，取自官方試題分析的全體考生統計，共 1,174 題）
  - 練習紀錄 Practice（migration forum 0008–0009）：每做一次記一筆；同一次裡答錯再選，只記第一次選的；「答錯的」看最近一次
  - 特殊計分要標在題目上（exam_data.scoring_note）：112 英語閱讀第 1 題官方一律給分、數學非選 0–3 級分、寫作 0–6 級分
- **學測、分科的作答**（ceec_answers.json：111–115 年 72 份考卷的題數、官方答案、多選題號、評分原則網址，migration forum 0010）
  - 單選點了就對答案；多選勾好再對答案，只說錯幾個、不說是哪一個；選填題用按鍵（0–9、−、±）填格子，跟答案卡一樣
  - 選項是 (1)(2)(3) 的只有官方答案是數字的題目，非選擇題的小題 (1)(2) 不會被當成選項；分科生物用選項數分單選（4 個）、多選（5 個）
  - 非選擇題和國寫連到大考中心的評分原則 PDF；114 分科歷史第 14 題官方沒有答案、一律給分
  - 學測有「國寫」（12/31 加入），一份 2 題、每題 25 分
- **插入數學式**（math_input.js，編輯器是 MathLive 0.112.1、CDN 載入）：留言和「大家的問題」可以按按鈕寫分數、根號等；存成 \(LaTeX\)，寫價錢的 $ 不會被當成數學式
- 題目來源檔案：學測歷屆、分科歷屆資料夾（官方 PDF＋Word），切好的題目放 `115學測_數學A_題目` 這種資料夾，從後台檔案櫃匯入
  - 已切好（12/31）：學測數學A、數學B 111–115，分科數學甲 111–115、數學乙 114–115，共 17 份 321 題；接下來依序是物理／化學／生物／自然 → 社會科 → 國綜／英文／國寫
- 手機的科目選單：一進歷屆試題就打開（看得到會考、學測、分科）；選了篩選或換頁後收成一行「換科目」，不擋題目
- 解題留言：任何登入的帳號都能留言，不限老師
- 題目頁點開才看得到的內容（_exam_extras.html）：
  - 英聽逐字稿：cap_transcripts.json（111–115 年，取自官方試題分析的錄音稿），放在官方答案上面
  - 數學非選參考解答：forum/solutions/115會考_數學_非選1.txt，自己寫的過程，答案和官方評分指引一致；新年度照檔名新增檔案就會出現
  - 寫作：各級分重點＋官方樣卷連結（exam_data.py）。樣卷是學生的作文，**沒有取得同意前不轉貼全文**，只放官方連結
- 討論區沒有「已解決」；歷屆試題只能從後台刪除，「大家的問題」發問者可以刪自己的
- 一份考卷是 Exam，題目就是 Question（用 exam＋number 對應），同一題只開一個討論；歷屆試題不會出現在「大家的問題」列表，但搜尋找得到
- 後台也是三個檔案櫃（CapExam、GsatExam、AstExam，都是 Exam 的 proxy，migration forum 0007）：科目 → 年度 → 題目；「大家的問題」列表預設不含歷屆試題
- 後台的解題留言跟著題目：選單上沒有獨立入口，在題目頁最下面看和刪；列表有「留言數」欄，檢舉列表有「在哪一題」連結
- **考題只有管理員能放**：前台沒有新增或匯入功能，一般使用者只能看題、留言解題、在「大家的問題」發問
- 沒有整理成文字檔的考卷，用後台檔案櫃的「上傳截圖」：檔名就是題號（1.png），已經有的會跳過
- 新年度的考卷要到後台自己新增
- **匯入整科題目**（forum/importer.py，migration forum 0005–0006）：在後台檔案櫃最上面選「115會考_數學_題目」這種資料夾，依資料夾名稱自動放進對的科目和年度
  - 格式：一題一個 UTF-8 文字檔（01.txt、非選1.txt），圖片、音檔用 `[圖片：01.png]`、`[音檔：01.mp3]` 標位置；數學式用 `$LaTeX$`，表格用 `|` 直線
  - 有任何檔案對不上就整批不匯入；再匯入一次會更新內容、保留留言；使用者自己開的討論不會被蓋掉
  - 顯示：forum/templatetags/exam_text.py 轉成網頁，數學式用 KaTeX（jsdelivr CDN）
- 會考分成國文、英語閱讀、英語聽力、數學（25 選擇＋2 非選）、社會、自然、寫作；111–115 年官方答案與通過率在 forum/cap_answers.json，題目頁可以點開看答案
- 只放正式考題截圖並註明出處；不放補習班詳解、模擬考、會考參考本；國文英文長篇引文先避開

## 期末計畫（2026-12-18 定案，週一 12/21 下午上台）

目標：趁期末把網站做到可上架的完整度，小細節之後修。評分：上台 40、物件存儲 10、Celery 5、Celery Beat 5、快取 10、報告 1~20、架構複雜度 1~10。

週一前：
- [x] 0. commit 現有進度（`.gitignore` 已補 `.claude/settings.local.json`、`staticfiles/`）
- [x] 1. WhiteNoise、靜態檔整理
- [x] 2. Redis（改用 Docker 跑 redis:7-alpine，不用 Memurai）快取老師列表／搜尋／科目，老師改資料時清快取；列表改 Ajax 換頁
- [x] 3. Celery＋Beat：背景寄通知信（邀請、回覆、應徵、選上、**符合科目的新案件通知老師**、試教邀請與回覆、影片審核結果）；每日排程（邀請 48 小時未回提醒、上課 3 天後提醒評價、每小時心跳）
- [x] 4. 買網域＋Cloudflare＋Tunnel，用正式網址展示
  - 網域 `yourtrustworthytutors.com`（2026-12-19 在 Cloudflare 購買，auto-renew 目前關閉，2027/12 到期）
  - Tunnel `fangxin-laptop`：cloudflared 以 Windows 服務安裝在筆電；Route（Published application）根網域 → `http://127.0.0.1:8000`
  - 展示時用正式設定跑：`$env:DJANGO_SETTINGS_MODULE="config.settings.prod"` → `collectstatic` → `runserver`（prod 已設 SECURE_PROXY_SSL_HEADER、CSRF_TRUSTED_ORIGINS；.env 有 DJANGO_ALLOWED_HOSTS、DATABASE_URL=sqlite）
- [x] 5. Resend 寄信（2026-12-19 完成：Cloudflare Auto configure 加 DNS；base.py 改用 EMAIL_* 設定，.env 設 smtp.resend.com，寄件人 noreply@yourtrustworthytutors.com，測試信已收到）
- [x] 6. R2 物件存儲（公開：照片影片；私密：證件、聊天圖片）
  - bucket `fangxin-media`（Standard、不公開、無自訂網域）；R2 內 `public/`＝動態照片影片與試教影片（簽名網址 1 小時有效），`private/`＝證件、聊天圖片（不產生網址，只能經檢查權限的 View 讀）
  - `.env` 有 `R2_BUCKET_NAME` 才用 R2，沒填就存本機；測試一律存本機
  - 上傳上限：照片 5 MB、試教影片原始檔 2 GB（直接傳 R2）、證件 10 MB（經 Cloudflare 單次上傳上限 100 MB、R2 免費 10 GB）
  - 舊檔搬上 R2：`uv run manage.py sync_media_to_r2`（可重複執行）
  - ⚠ R2 API 金鑰（Object Read & Write、只限此 bucket）2027/6 中到期，上線前或到期前要換新
- [ ] 7. 簡報：主軸「從期中到上線」

週一前一併做的產品修改：
- [x] 評價防灌水：媒合後雙方按「已上第一堂課」才開放評價
- [x] 試教影片：TutorProfile 加專屬欄位，個人頁置頂、列表徽章、可篩選
- [x] 老師的「我應徵過的案件」頁（看應徵狀態）
- [x] 教學風格標籤（老師多選、列表篩選）

12/22 之後、改用 Postgres 重建資料庫之前（資料表變動集中在這之前）：
- [ ] 家長／學生帳號規則（未成年學生與老師私訊，家長要看得到嗎）
- [x] Google 登入（12/20 完成：allauth Google provider，第一次登入補填顯示名稱與手機，同信箱自動綁定舊帳號；金鑰在 `.env` 的 GOOGLE_CLIENT_ID／GOOGLE_CLIENT_SECRET，沒填就不顯示按鈕；Google Cloud 專案「放心家教」已發布）
- [ ] Postgres（Docker Compose 已有，改資料庫時重置 migration）、登入次數限制
- [ ] 第三方登入下一批（12/20 決定，12/22 考完再做，依序）：
  1. 隱私權政策與服務條款頁（約 1 小時）— LINE 申請信箱權限需要隱私權政策網址
  2. LINE 登入（約 1.5 小時＋LINE Developers 審核）— 台灣家長最常用；要申請「取得使用者信箱」權限，沒綁信箱的使用者在補資料頁自己填並寄驗證信
  - 不做：Facebook（國高中生少用、Meta 審核麻煩）、Apple（年費約 US$99，只有網站不需要）、簡訊驗證碼（每封要錢，有營收再說）
- [x] VPS：實際是 Linode **1 GB**（Nanode，25 GB 硬碟，東京；12/25 確認），加了 2 GB swap、調低服務用量；老師變多或變慢再升級 2 GB（約 US$12/月）（12/19 完成，見「目前狀態 > VPS」）
- [ ] GitHub Actions 自動部署（可上架後再做）

## 目前狀態

### 交接（2026-12-19 14:10，新對話從這裡接）
- 今天完成：Resend 寄信、seed_demo 補資料、上面「12/19 新增功能」全部（含後台影片審核頁、動態只放照片、試教影片說明）、Docker 部署檔；測試 139 個全部通過
- ✅ 2026-12-19 15:00 網站已在 VPS 上線（筆電關機也能連），手機行動網路測試成功

### VPS（2026-12-19 上線）
- Linode 1 GB（加 2 GB swap `/swapfile`）、東京、Ubuntu 24.04，IP 172.104.66.149，主機名 tutor-web；SSH 用筆電的金鑰（id_ed25519，有密碼）登入 `ssh root@172.104.66.149`
- 程式碼在 `/opt/fangxin`（git clone 公開 repo），`.env` 在 `/opt/fangxin/.env`（權限 600），資料庫在 `/opt/fangxin/data/db.sqlite3`（**VPS 上這份才是正式資料**，筆電上的只是 12/19 的舊備份）
- 防火牆 ufw 只開 SSH；nginx 已停用（不需要）
- Tunnel `fangxin-vps`（cloudflared 跑在 docker-compose 裡），路由 根網域 → `http://web:8000`；筆電的 `fangxin-laptop` 已拿掉路由，留著當備案（要切回去：VPS 路由刪掉、laptop 加回 `http://127.0.0.1:8000`）
- 更新網站：筆電 push 之後，在 VPS 執行 `cd /opt/fangxin && git pull && docker compose up -d --build`（web 啟動時會自動 migrate、collectstatic）
- 看狀態／紀錄：`docker compose ps`、`docker compose logs web --tail 50`（worker、video、beat 同理）
- ⚠ 12/19 截圖曾露出 R2 Secret Key 與 Resend API key → 要換新金鑰，筆電與 VPS 的 `.env` 都要改，改完 VPS 執行 `docker compose up -d`
- （VPS 上線後，展示不用再開筆電的服務；以下是筆電當備案時的開法）展示時要開：Docker Desktop、server（`$env:DJANGO_SETTINGS_MODULE="config.settings.prod"` → collectstatic → runserver）、worker（`uv run celery -A config worker --loglevel=info --pool=solo`）、Beat（`uv run celery -A config beat --loglevel=info`）；筆電關掉自動睡眠
- 本機檢查用 `$env:DJANGO_SETTINGS_MODULE="config.settings.dev"` → runserver → http://127.0.0.1:8000
- 下一步：① 12/21 上台（簡報 https://claude.ai/artifact/Eu9PiUbBbYsE8Ppn64JCPj ，線上播放，PPT 匯出標題字型需另裝霞鶩文楷）② 12/22 機率考試 ③ 考完：換掉外洩的 R2、Resend 金鑰 → 隱私權政策 → LINE 登入 → 試教確認接「已上第一堂課」
- 12/20：Google 登入上線（測試 143 個全部通過）；修正老師列表露出多行 {# #} 註解
- 12/21（一）下午上台；12/22 機率考試

- 2026-12-19 凌晨：完成 WhiteNoise、Redis 快取（版本號失效）＋Ajax 列表、Celery 通知信＋Beat（邀請提醒、評價提醒、心跳）、評價防灌水、試教影片、教學風格標籤、我的應徵頁、改名放心家教；django-celery-beat 不支援 Django 6.1，排程改寫在 CELERY_BEAT_SCHEDULE
- 12/25：影片審核頁保留所有影片、申訴與 7 天自動刪除（測試 152 個全部通過）
- 12/26：改名燭光家教網、地區與 SEO 頁面（測試 177 個全部通過）；待做：Google Search Console 驗證網域並提交 sitemap、Google 登入畫面改名、確認 10 分鐘影片在 1 GB 主機上壓得完

- 期中功能全部完成：搜尋篩選、邀請、聊天（含圖片、已讀）、評價、身分認證、老師動態
- 有測試：`uv run manage.py test apps`

## 下一步 / 想法

- [x] 清除 `TutorProfile = TeacherProfile` 別名
- [x] 依命名規則把 `TeacherProfile` 一組改回 `TutorProfile`（migration 0006）
- [x] 改為自訂 User model，併入 UserProfile、整理聯絡方式（見上方「個人資料結構」）
- [x] 登入錯誤訊息分開提示（2026-11-07）
- [x] 學生刊登案件、老師應徵（2026-11-07，需跑 `makemigrations matching`）
- [x] 老師的「我應徵過的案件」總覽頁
- [x] `seed_demo` 加範例案件、試教影片（`--video 路徑`）、教學風格
- [ ] 正式上線：上傳檔案改 Cloudflare R2、主機 Linode 2GB（見「期末＝上線前置」）
- [ ] 隱私權政策、服務條款（使用者多為未成年）；登入次數限制
- [ ] 收費：學生預約時綁卡，雙方確認上課後於上課當天自動扣款（金流候選：綠界、藍新、Stripe）
- [x] 影片轉檔（12/25 用 ffmpeg 壓成 720p）；使用者變多時再考慮串流服務

## 給 Claude 的工作規則

- 先讀這份，需要時再讀相關的一兩個檔案，不要整個專案掃一遍
- 直接在檔案做局部修改，不要在回覆裡重貼整個檔案
- 我是網頁開發新手：說明概念為主，不用逐行解釋
- 討論出新的專案決定或功能想法時，回答完問我是否要更新這份 PROJECT.md
- 所有帳號、服務、工具整理在「燭光家教網總覽」卡片頁：https://claude.ai/artifact/6XYmDEv2QrWFkh2X7KZWnr 。新增、換掉或停用任何帳號、服務、工具、金鑰時，更新那一頁的卡片，並在對話裡給我連結；只記用哪個帳號，不寫密碼或金鑰
