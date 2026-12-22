把 AWS IoT Core 建立 Thing 時下載的憑證放在這個資料夾（不會被上傳到 GitHub）：

- `device.pem.crt`　裝置憑證
- `private.pem.key`　私密金鑰
- `AmazonRootCA1.pem`　根憑證

檔名不同的話，請修改 `.env` 裡的 `AWS_CERT`、`AWS_KEY`、`AWS_CA`。
