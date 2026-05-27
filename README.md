# Jetson Webcam + Airoco CO2 Dashboard

Jetson Nano に接続された Web カメラで人数を推定し、Airoco の最新 CO2 濃度を取得して同じ画面に表示する小型ダッシュボードです。

## 構成

- `server.py`: HTTP サーバー。Airoco API の取得、Jetson Nano のカメラ取得、OpenCV による人数推定、MJPEG 配信を担当します。
- `static/index.html`: モニタリング画面本体。
- `static/app.js`: Jetson カメラ配信の開始/停止、人数表示、CO2 更新処理、混雑レベル推定。
- `static/tower.html`: Jetson カメラを使った人間タワーバトル画面。
- `static/matter.min.js`: 人物ピースの落下・衝突に使う Matter.js。
- `static/tower.js`: 人物切り抜きピースの投下、物理シミュレーション、赤青チームの管理。
- `static/styles.css`: ダッシュボードとバトル画面の表示。

人物検出は Jetson Nano 側の OpenCV HOG 人検出を使います。フレームの明るさ補正、信頼度フィルタ、重複枠の統合、短時間の追跡補正で検出を安定させます。ブラウザ側のカメラ API は使いません。

混雑レベルは、検出人数、現在の CO2 濃度、ブラウザで蓄積した直近の Airoco CO2 履歴から算出します。履歴の 20 パーセンタイルを基準値にし、現在値との差分と直近変化量を加味して `すいてる` から `超満員` までの 5 段階で表示します。

## 起動

```bash
python3 server.py
```

Jetson Nano 上のブラウザ、または同じネットワーク上の別端末から次を開きます。

```text
http://localhost:8000
```

別端末から見る場合は `localhost` を Jetson Nano の IP アドレスに置き換えます。

```text
http://<jetson-nano-ip>:8000
```

## 人間タワーバトル

追加ページは次で開けます。

```text
http://localhost:8000/tower.html
```

Jetson Nano のカメラ映像を開始すると、OpenCV の人物検出枠から一番大きい人物を切り抜いた透明PNGを作成できます。「切り取って落とす」で、その人物画像を Matter.js の物理ボディとして落とし、どうぶつタワーバトル風に積み上げます。落下位置は検出された人物の横位置に追従します。

## カメラ設定

USB Web カメラは既定で `/dev/video0` を使います。別のカメラを使う場合は `.env` に設定してください。

```text
CAMERA_SOURCE=/dev/video0
CAMERA_WIDTH=640
CAMERA_HEIGHT=480
CAMERA_STREAM_FPS=8
CAMERA_DETECT_EVERY=2
CAMERA_DETECT_MAX_WIDTH=640
CAMERA_DETECT_WIN_STRIDE=4
CAMERA_DETECT_PADDING=16
CAMERA_DETECT_SCALE=1.03
CAMERA_MIN_PERSON_HEIGHT=56
CAMERA_MIN_PERSON_ASPECT=0.25
CAMERA_MAX_PERSON_ASPECT=0.85
CAMERA_MIN_PERSON_AREA_RATIO=0.003
CAMERA_NMS_IOU=0.35
CAMERA_TRACK_IOU=0.25
CAMERA_TRACK_SMOOTHING=0.65
CAMERA_DETECTION_HOLD_FRAMES=2
```

確認コマンドの例:

```bash
ls /dev/video*
```

カメラを開けない場合は、USB 接続、`/dev/video0` の存在、実行ユーザーの `video` グループ権限を確認してください。

検出しきい値を下げると見逃しが減り、上げると誤検出が減ります。暗い部屋や遠い人物では `CAMERA_DETECT_MAX_WIDTH` を 640 以上、`CAMERA_DETECT_EVERY` を 1 にすると検出しやすくなりますが、Jetson Nano の CPU 負荷は上がります。

## Airoco

`.env` に `AIROCO_API_URL` を設定済みです。別のセンサーを使う場合は `.env.example` を参考に `.env` を更新してください。

複数センサーが返る場合、代表値は CO2 の最大値です。特定センサーだけを代表値にする場合は `.env` に `AIROCO_SENSOR_NAME` または `AIROCO_SENSOR_NUMBER` を追加してください。

## API

```text
GET /api/co2
GET /api/vision
GET /camera.mjpg
GET /person-cutout.png
GET /api/camera/stop
```

`/api/co2` は Airoco のレスポンスから CO2、温度、湿度、測定時刻を抽出します。`/api/vision` は Jetson Nano 側の人数推定ステータス、人物検出枠、フレームサイズを返します。`/person-cutout.png` は最新フレームから人物を切り抜いたPNGを返します。

```json
{
  "ok": true,
  "co2": 760,
  "temperature": 24.3,
  "humidity": 48,
  "measured_at": "2026-05-20T09:00:00+09:00",
  "fetched_at": "2026-05-20T09:00:03+09:00",
  "demo": false
}
```
