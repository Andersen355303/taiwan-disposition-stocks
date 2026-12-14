# 台股處置股名單

公開網頁，顯示次一交易日台股處置中的證券名單，資料來自臺灣證券交易所與證券櫃檯買賣中心官方公告。每個交易日盤後由 GitHub Actions 自動更新，不需要人工核准；網址固定不變，可直接貼到 LINE 群組。

## 檔案

- `index.html` — 頁面（手機優先）：六個摘要方格點選跳轉、搜尋代號／股名、上市／上櫃篩選、含權證／可轉債切換、依處置迄日分組、展開處置原因與措施、即將進入處置警戒名單（含處置條件）、出關名單、注意股名單、複製名單文字、回到最上面按鈕。區段順序：即將進入處置警戒 → 出關 → 處置中名單 → 注意股名單。
- `data.json` — 目前名單資料，由 `generate.py` 產生。
- `generate.py` — 抓取官方公告並產生 `data.json`（Python 標準函式庫，無需安裝套件）。
- `.github/workflows/update.yml` — 週一至週五台北時間 19:05 與 20:35 自動執行更新，有變更才 commit。

## 資料來源

- 上市：臺灣證券交易所「公布處置有價證券資訊」
  `https://www.twse.com.tw/announcement/punish?response=json`
- 上櫃：證券櫃檯買賣中心「上櫃處置有價證券」
  `https://www.tpex.org.tw/www/zh-tw/bulletin/disposal`
  （櫃買中心 OpenAPI 的處置資料更新較慢，會漏掉最新公告，故使用網站 JSON 端點。）
- 注意股：證交所「公布注意有價證券資訊」
  `https://www.twse.com.tw/announcement/notice?response=json`；
  櫃買中心「上櫃注意有價證券」
  `https://www.tpex.org.tw/www/zh-tw/bulletin/attention`
- 交易日判斷：證交所市場開休市日期
  `https://www.twse.com.tw/holidaySchedule/holidaySchedule?response=json`

「即將進入處置警戒」依證交所／櫃買中心「公布注意累計次數可能達處置標準」官方名單，排除已在處置中者，並以注意公告計算連續／近5／10／30日次數；若次一交易日再列注意（第一款至第八款）即達處置標準。「注意股名單」為最新公告日當天上市＋上櫃全部被列注意的證券（同檔多筆公告合併款別與原因），依接近處置標準的程度排序（連續第一款／3、連續注意／5、近10日／6、近30日／12 取最高比例），並標示是否已在警戒名單或處置中。名單日期為最新公告的次一交易日；重疊的再次處置以最新公告為準；出關名單為處置迄日為前一交易日、且次一交易日已不在處置中的證券。興櫃處置目前未納入。

## 首次設定（只需做一次）

1. 在 GitHub 建立一個公開 repository（例如 `taiwan-disposition-stocks`），不要勾選自動建立 README。
2. 把本資料夾所有檔案推到該 repository 的 `main` 分支，包含 `.github/workflows/update.yml`。
3. 到 repository 的 **Settings → Pages**，Source 選 **Deploy from a branch**，Branch 選 **main**、資料夾選 **/ (root)**，按 Save。
4. 等一兩分鐘，Pages 會給出網址（形如 `https://<帳號>.github.io/taiwan-disposition-stocks/`）。把這個網址貼到 LINE 群組一次即可，之後每天自動更新，網址不變。
5. 可到 **Actions** 分頁手動執行一次「Update disposition list」確認排程與權限正常。若 Actions 被停用，先在 Actions 分頁啟用 workflows。

## 本機測試

```sh
python3 generate.py
python3 -m http.server 8000
# 開啟 http://localhost:8000
```

實際處置期間與措施以證交所、櫃買中心官方公告為準。
