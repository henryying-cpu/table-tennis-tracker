# 乒乓波賽事追蹤

手機優先嘅乒乓波賽事追蹤頁：國乒優先，其次港隊及其他焦點賽。只收錄賽程、對陣、比分、勝負、晉級情況同交手紀錄，全部香港時間、繁體中文。

**網站：** https://henryying-cpu.github.io/table-tennis-tracker/

## 每日自動更新

- `.github/workflows/daily-update.yml` 喺 GitHub 上面每日 **07:05（香港時間）** 自動運行，亦可以喺 repo 嘅 **Actions** 分頁撳 **Run workflow** 即刻手動更新。
- Workflow 會行 `scripts/update_data.py`，查核 WTT 官方賽果 feed，將最新賽果寫入 `data.json`，有變化就自動 commit 同 push，GitHub Pages 隨即更新。
- 網頁每次開啟都會重新讀取 `data.json`（唔用快取），所以見到嘅永遠係最新一次更新嘅資料。
- 如果來源暫時讀唔到，會保留上次確認嘅資料並喺頁面標示「未能更新」，唔會將舊比分扮即時。

## 設定

`config.json` 可以改：

- `trackedPlayers`：球員追蹤名單（預設馬龍、樊振東、孫穎莎、王曼昱）
- `wttEventIds`：指定要查核嘅 WTT 賽事 id
- `wttScanFrom` / `wttScanTo`：每日掃描新賽事 id 嘅範圍

## 檔案

- `index.html` — 網頁（Muse template 風格，手機優先）
- `data.json` — 賽事資料，由 workflow 每日更新
- `scripts/update_data.py` — 更新程式
- `.github/workflows/daily-update.yml` — 每日定時 workflow
