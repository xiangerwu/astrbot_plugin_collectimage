# ImageTagger 群組圖片收集外掛

適用於 [AstrBot](https://github.com/astrbotdevs/astrbot) 的 aiocqhttp 平台。本機版 `v1.10.0+local.3`，歷次修改請見 [更新紀錄](CHANGELOG.md)。

## 安裝與啟用

1. 在 AstrBot 的 `data/plugins/` 目錄執行以下指令，取得本機修改版。

   ```bash
   git clone -b local/fix-1.10.0 https://github.com/xiangerwu/astrbot_plugin_collectimage.git
   ```

2. 在 AstrBot 管理介面重新載入外掛。圖片與 SQLite 資料庫存放在 `data/plugin_data/astrbot_plugin_collectimage/`。
3. 在外掛設定的 `allowed_groups` 加入群組編號。預設清單為空，外掛不會自動收圖。
4. 若要使用 WebUI，請先設定至少 8 個字元的非預設密碼，再開啟 `webui_enabled`。預設網址為 `http://127.0.0.1:9192/`。

## 自動收圖

- `enable_llm_filter` 是總開關。關閉後，外掛會略過一般圖片和合併轉傳訊息，也會略過尚未開始處理的佇列項目。
- 開啟收圖後，外掛會檢查圖片尺寸，透過 MD5 比對相同檔案，並預設使用 8×8 與 16×16 的 dHash 比對縮放或重新壓縮過的圖片。下載時會檢查公開 IP 位址、檔案大小與像素總數。
- 若只想保存圖片，請關閉 `enable_llm_content`。符合尺寸及重複比對條件的圖片會直接收錄，不會呼叫 VLM、JEV 或 AnimeTrace。這兩個自動收圖開關不影響手動搜尋與 WebUI 重新分析。
- 啟用內容辨識時，預設由視覺模型（VLM）篩選圖片。若開啟 `jev_filter_enabled` 且填入金鑰，VLM 會先產生英文摘要，交由 JEV 判斷。若 JEV 無法判斷，會改用 VLM 篩選。
- 通過篩選後，VLM 會產生描述，並從 [標籤庫](tags_library.json) 選取性別、髮型、眼睛、服裝、姿勢、風格與表情標籤。角色與作品優先採用 AnimeTrace 的辨識結果，未命中時採用 VLM 的結果。

## 聊天指令

| 指令 | 用途 |
| --- | --- |
| `/moe` | 隨機傳回一張圖片。 |
| `/moe <關鍵字>` | 先搜尋角色、作品與別名，再搜尋標籤及描述。支援繁簡中文與日文別名。 |
| `/moe <關鍵字> <數量>` | 隨機傳回符合條件的圖片，一次最多 10 張。例如 `/moe Summer Pockets 3`。 |
| `/moe stats` | 顯示圖庫收錄總張數。 |
| `/moe delete` | 僅限管理員。引用圖片訊息後傳送此指令，依 MD5、感知雜湊或訊息中的 `#編號` 比對並刪除圖片。 |
| `/moe delete <編號> [編號...]` | 僅限管理員。刪除圖片檔案與紀錄。以空格或逗號分隔，一次最多 10 筆，例如 `/moe delete 12 34`。 |

## WebUI 與圖庫維護

WebUI 提供淺色與深色主題。捲動圖庫可載入更多圖片，點選圖片後可在右側編輯角色、作品與描述，重新分析圖片或按空白鍵確認。統計頁以日曆熱圖呈現每日收錄量。管理介面也可查看外掛設定與即時日誌。

外掛啟動時會補算缺少或格式過舊的 `phash`。若要檢查既有圖庫中的相似圖片，可向 WebUI 傳送以下請求。

```http
POST /api/maintenance/dedup
Content-Type: application/json

{"dry_run": true, "threshold": 24}
```

預設只列出統計與範例。**將 `dry_run` 改為 `false` 會刪除圖片檔案與紀錄**。每組只保留一張，依序優先保留已確認、有檔案及較早收錄的圖片。

## 設定參考

可在 AstrBot 或 WebUI 調整設定，另見 [設定結構](_conf_schema.json) 與 [設定範例](config.json.example)。

### 群組收圖與回覆

| 設定鍵 | 型別 | 預設值 | 說明 |
| --- | --- | --- | --- |
| `allowed_groups` | `list` | `[]` | 允許自動收圖的群組編號清單。留空時不處理任何群組訊息。 |
| `min_image_width` | `int` | `600` | 自動收圖的最小寬度（像素）。略過寬度不足的圖片。 |
| `min_image_height` | `int` | `600` | 自動收圖的最小高度（像素）。略過高度不足的圖片。 |
| `duplicate_reply_probability` | `int` | `0` | 收到重複圖片時引用原訊息並回覆的機率（0–100）。0 表示不回覆，100 表示每次都回覆。 |
| `duplicate_reply_messages` | `list` | 三則預設回覆 | 收到重複圖片時，隨機選用其中一則訊息回覆。 |
| `enable_phash_dedup` | `bool` | `true` | 使用感知雜湊（dHash）比對相似圖片，例如重新壓縮或縮放的圖片。關閉後僅以 MD5 比對完全相同的檔案。 |
| `phash_threshold` | `int` | `24` | 判定圖片相似的漢明距離上限（0–128）。數值越大，越容易把不同圖片判定為重複，建議設為 20–28。 |

### 模型與篩選

| 設定鍵 | 型別 | 預設值 | 說明 |
| --- | --- | --- | --- |
| `enable_llm_filter` | `bool` | `true` | 群組自動收圖總開關。關閉後停止收集一般圖片及合併轉傳中的圖片。 |
| `enable_llm_content` | `bool` | `true` | 自動收圖時啟用內容辨識。關閉後保留尺寸檢查及重複圖片比對，略過模型篩選、角色辨識、標籤與描述生成。 |
| `llm_provider_id` | `string` | `""` | 圖片篩選、標籤與描述生成使用的模型提供者 ID。留空時優先使用目前對話的預設提供者，再嘗試第一個可用的提供者。 |
| `filter_prompt` | `string` | 內建提示詞 | 視覺模型（VLM）用來判斷圖片是否適合作為繪畫素材的提示詞。 |
| `jev_filter_enabled` | `bool` | `false` | 啟用 JEV（Experiential Labs System One）篩選。關閉、未填 API 金鑰或服務異常時，改用 VLM 篩選。 |
| `jev_filter_api_key` | `string` | `""` | Experiential Labs API 金鑰（以 xpl_ 開頭）。 |
| `jev_filter_api_base` | `string` | `"https://api.experientiallabs.ai/v1"` | Experiential Labs API 基底網址。 |
| `jev_filter_model` | `string` | `"jev-latest"` | JEV 篩選使用的模型名稱。 |
| `jev_filter_threshold` | `int` | `50` | JEV 判定圖片有效的機率門檻（1–99%）。noul 機率達到此值即視為有效。 |

### 檔案、縮圖與分頁

| 設定鍵 | 型別 | 預設值 | 說明 |
| --- | --- | --- | --- |
| `max_file_size_mb` | `int` | `2` | 角色辨識前的壓縮門檻（MB）。超過此大小的圖片會先等比例縮放並壓縮。 |
| `max_download_size_mb` | `int` | `10` | 自動下載及 WebUI 上傳時，每張圖片的檔案大小上限（MB）。 |
| `max_image_pixels` | `int` | `40000000` | 允許處理的圖片像素總數上限，預設為 4,000 萬像素。 |
| `max_image_dimension` | `int` | `2000` | 壓縮後圖片的最長邊長（像素）。縮放時保留原始比例。 |
| `jpeg_quality` | `int` | `85` | JPEG 壓縮品質（1–100）。數值越高，畫質越好，檔案也越大。 |
| `thumbnail_size` | `int` | `300` | WebUI 縮圖的最長邊長（像素），建議設為 200–400。 |
| `thumbnail_cache_size` | `int` | `500` | 保留舊版設定鍵。縮圖儲存在外掛資料目錄的 cache/thumbs/，此數值不限制磁碟快取張數。 |
| `max_api_images` | `int` | `50` | API 每頁最多傳回的圖片張數，適用於 WebUI 圖庫及搜尋結果。 |

### WebUI 與存取權限

| 設定鍵 | 型別 | 預設值 | 說明 |
| --- | --- | --- | --- |
| `webui_enabled` | `bool` | `false` | 啟用 WebUI 管理介面，可在瀏覽器中瀏覽、編輯及搜尋圖片，並管理別名。 |
| `webui_port` | `int` | `9192` | WebUI 監聽連接埠。請以 http://主機位址:連接埠/ 開啟管理介面。 |
| `webui_host` | `string` | `"127.0.0.1"` | WebUI 監聽位址。預設僅限本機存取。若要開放區域網路存取，可設為 0.0.0.0，並搭配反向代理與 HTTPS。 |
| `webui_password` | `string` | `""` | WebUI 登入密碼。啟用前請設定至少 8 個字元的非預設密碼。 |
| `cors_origins` | `list` | `[]` | 允許跨來源存取的來源清單（CORS）。留空時僅允許同源請求。請填寫完整來源，例如 https://example.com。 |

## 專案結構與授權

- `main.py` 處理群組訊息、圖片分析與聊天指令。
- `database.py` 管理 SQLite 資料庫、別名搜尋與統計。
- `web_server.py` 提供 WebUI API、檔案上傳與縮圖磁碟快取。
- `web/` 包含管理介面、樣式與字型，`tests/` 包含單元測試。

本專案採用 [MIT 授權條款](LICENSE)。
