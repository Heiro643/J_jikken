#!/usr/bin/env python3
import json
import math
import mimetypes
import os
import random
import re
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DEFAULT_PORT = 8000
DEFAULT_AIROCO_BASE_URL = "https://airoco.necolico.jp/data-api/latest"
SENSITIVE_QUERY_KEYS = set([
    "subscription-key",
    "subscription_key",
    "api-key",
    "apikey",
    "key",
    "token",
])

CO2_KEYS = set([
    "co2",
    "co2ppm",
    "co2value",
    "co2concentration",
    "carbondioxide",
    "carbondioxideppm",
    "carbonddioxide",
    "二酸化炭素",
    "二酸化炭素濃度",
])
TEMPERATURE_KEYS = set([
    "temp",
    "temperature",
    "temperaturec",
    "temperaturedegreec",
    "celsius",
    "温度",
])
HUMIDITY_KEYS = set([
    "humidity",
    "humid",
    "relativehumidity",
    "rh",
    "湿度",
])
TIMESTAMP_KEYS = set([
    "time",
    "timestamp",
    "datetime",
    "date",
    "createdat",
    "updatedat",
    "measuredat",
    "observedat",
    "receivedat",
    "測定時刻",
    "取得時刻",
])
VALUE_KEYS = set(["value", "val", "reading", "latest", "current", "data"])
LABEL_KEYS = set(["name", "label", "key", "type", "field", "item", "sensor", "measure", "measurement"])

_CACHE = {
    "expires_at": 0.0,
    "payload": None,
}

CAMERA = None


_YOLO_CFG_URL = "https://raw.githubusercontent.com/AlexeyAB/darknet/master/cfg/yolov4-tiny.cfg"
_YOLO_WEIGHTS_URL = "https://github.com/AlexeyAB/darknet/releases/download/darknet_yolo_v4_pre/yolov4-tiny.weights"


def _is_jetson():
    return os.path.exists("/etc/nv_tegra_release")


def _best_dnn_backend(cv2):
    if _is_jetson() and hasattr(cv2.dnn, "DNN_BACKEND_CUDA") and hasattr(cv2.dnn, "DNN_TARGET_CUDA"):
        return cv2.dnn.DNN_BACKEND_CUDA, cv2.dnn.DNN_TARGET_CUDA, "cuda"
    return cv2.dnn.DNN_BACKEND_OPENCV, cv2.dnn.DNN_TARGET_CPU, "cpu"


def _download_file(url, dest_path):
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    tmp_path = dest_path + ".tmp"
    try:
        req = Request(url, headers={"User-Agent": "ex1-iot-dashboard/1.0"})
        with urlopen(req, timeout=120) as response:
            with open(tmp_path, "wb") as fp:
                while True:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    fp.write(chunk)
        os.replace(tmp_path, dest_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def load_env_file(path):
    if not os.path.exists(path):
        return
    with open(path, "r") as fp:
        for line in fp:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def normalize_key(value):
    text = str(value).strip().lower()
    text = text.replace("co₂", "co2").replace("ｃｏ２", "co2").replace("℃", "c")
    text = text.replace("ＣＯ２".lower(), "co2")
    return re.sub(r"[\s_\-./:()\[\]{}]+", "", text)


def parse_number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if math.isfinite(float(value)):
            return float(value)
        return None
    if isinstance(value, str):
        match = re.search(r"-?\d+(?:\.\d+)?", value.replace(",", ""))
        if match:
            try:
                return float(match.group(0))
            except ValueError:
                return None
    return None


def compact_number(value):
    if value is None:
        return None
    rounded = round(float(value), 1)
    if rounded.is_integer():
        return int(rounded)
    return rounded


def label_matches(label, candidates):
    key = normalize_key(label)
    if key in candidates:
        return True
    if candidates is CO2_KEYS and "co2" in key:
        return True
    if candidates is TEMPERATURE_KEYS and ("temp" in key or "temperature" in key or "温度" in key):
        return True
    if candidates is HUMIDITY_KEYS and ("humid" in key or key == "rh" or "湿度" in key):
        return True
    return False


def find_label_value(obj, candidates):
    if isinstance(obj, dict):
        label = None
        value = None
        for key, item in obj.items():
            normalized = normalize_key(key)
            if normalized in LABEL_KEYS and isinstance(item, str):
                label = item
            if normalized in VALUE_KEYS:
                value = item
        if label is not None and label_matches(label, candidates):
            number = parse_number(value)
            if number is not None:
                return number
        for item in obj.values():
            found = find_label_value(item, candidates)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = find_label_value(item, candidates)
            if found is not None:
                return found
    return None


def find_number(obj, candidates):
    found = find_label_value(obj, candidates)
    if found is not None:
        return found

    if isinstance(obj, dict):
        for key, value in obj.items():
            normalized = normalize_key(key)
            if normalized in candidates or label_matches(key, candidates):
                number = parse_number(value)
                if number is not None:
                    return number
                nested = find_number(value, candidates)
                if nested is not None:
                    return nested
        for value in obj.values():
            nested = find_number(value, candidates)
            if nested is not None:
                return nested
    elif isinstance(obj, list):
        for item in obj:
            nested = find_number(item, candidates)
            if nested is not None:
                return nested
    return None


def format_timestamp(value):
    if value is None:
        return None
    number = parse_number(value)
    text = str(value).strip()
    if number is not None and re.fullmatch(r"\d+(?:\.0+)?", text):
        timestamp = float(number)
        if timestamp > 100000000000:
            timestamp = timestamp / 1000.0
        try:
            return datetime.fromtimestamp(timestamp, timezone.utc).astimezone().isoformat(timespec="seconds")
        except (OverflowError, OSError, ValueError):
            return text
    return text


def find_timestamp(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            normalized = normalize_key(key)
            if normalized in TIMESTAMP_KEYS and isinstance(value, (str, int, float)):
                return format_timestamp(value)
        for value in obj.values():
            nested = find_timestamp(value)
            if nested is not None:
                return nested
    elif isinstance(obj, list):
        for item in obj:
            nested = find_timestamp(item)
            if nested is not None:
                return nested
    return None


def direct_number(obj, candidates):
    if not isinstance(obj, dict):
        return None
    for key, value in obj.items():
        if label_matches(key, candidates):
            number = parse_number(value)
            if number is not None:
                return number
    return None


def direct_text(obj, candidates):
    if not isinstance(obj, dict):
        return None
    for key, value in obj.items():
        if normalize_key(key) in candidates and value not in (None, ""):
            return str(value)
    return None


def direct_timestamp(obj):
    if not isinstance(obj, dict):
        return None
    for key, value in obj.items():
        if normalize_key(key) in TIMESTAMP_KEYS and value not in (None, ""):
            return format_timestamp(value)
    return None


def extract_sensor_readings(raw):
    readings = []
    seen = set()
    name_keys = set(["sensorname", "name", "room", "roomname", "location", "area", "areaname", "label"])
    number_keys = set(["sensornumber", "sensorid", "id", "deviceid", "device"])

    def walk(obj):
        if isinstance(obj, dict):
            co2 = direct_number(obj, CO2_KEYS)
            if co2 is not None:
                name = direct_text(obj, name_keys)
                number = direct_text(obj, number_keys)
                reading = {
                    "name": name or number or "Airoco sensor",
                    "number": number,
                    "co2": compact_number(co2),
                    "temperature": compact_number(direct_number(obj, TEMPERATURE_KEYS)),
                    "humidity": compact_number(direct_number(obj, HUMIDITY_KEYS)),
                    "timestamp": direct_timestamp(obj),
                }
                key = (reading["number"], reading["name"], reading["timestamp"])
                if key not in seen:
                    readings.append(reading)
                    seen.add(key)
            for value in obj.values():
                if isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(raw)
    return readings


def select_sensor_reading(readings):
    if not readings:
        return None

    desired_number = os.environ.get("AIROCO_SENSOR_NUMBER", "").strip()
    desired_name = os.environ.get("AIROCO_SENSOR_NAME", "").strip()
    if desired_number or desired_name:
        for reading in readings:
            if desired_number and reading.get("number") == desired_number:
                return reading
            if desired_name and desired_name in (reading.get("name") or ""):
                return reading

    mode = os.environ.get("AIROCO_PRIMARY_MODE", "max").strip().lower()
    if mode == "first":
        return readings[0]
    return max(readings, key=lambda item: item.get("co2") or -1)


def normalize_airoco_payload(raw):
    sensors = extract_sensor_readings(raw)
    selected = select_sensor_reading(sensors)
    if selected is not None:
        return {
            "co2": compact_number(selected.get("co2")),
            "temperature": compact_number(selected.get("temperature")),
            "humidity": compact_number(selected.get("humidity")),
            "measured_at": selected.get("timestamp"),
            "sensor": selected,
            "sensors": sensors,
            "raw": raw,
        }
    return {
        "co2": compact_number(find_number(raw, CO2_KEYS)),
        "temperature": compact_number(find_number(raw, TEMPERATURE_KEYS)),
        "humidity": compact_number(find_number(raw, HUMIDITY_KEYS)),
        "measured_at": find_timestamp(raw),
        "sensor": None,
        "sensors": sensors,
        "raw": raw,
    }


def configured_airoco_url():
    explicit_url = os.environ.get("AIROCO_API_URL", "").strip()
    if explicit_url:
        return explicit_url

    sensor_id = os.environ.get("AIROCO_ID", "").strip()
    subscription_key = os.environ.get("AIROCO_SUBSCRIPTION_KEY", "").strip()
    if not sensor_id or not subscription_key:
        return None

    base_url = os.environ.get("AIROCO_BASE_URL", DEFAULT_AIROCO_BASE_URL).strip()
    parts = urlsplit(base_url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    query.extend([("id", sensor_id), ("subscription-key", subscription_key)])
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def redact_url(url):
    if not url:
        return None
    parts = urlsplit(url)
    redacted_query = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if normalize_key(key) in SENSITIVE_QUERY_KEYS or key.lower() in SENSITIVE_QUERY_KEYS:
            redacted_query.append((key, "********"))
        else:
            redacted_query.append((key, value))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(redacted_query), parts.fragment))


def demo_payload():
    tick = time.time()
    co2 = 780 + (180 * math.sin(tick / 47.0)) + (45 * math.sin(tick / 11.0))
    temp = 24.0 + (1.4 * math.sin(tick / 91.0))
    humidity = 48 + (8 * math.sin(tick / 64.0))
    return {
        "ok": True,
        "demo": True,
        "co2": int(max(420, co2)),
        "temperature": compact_number(temp),
        "humidity": int(max(20, min(85, humidity))),
        "measured_at": now_iso(),
        "fetched_at": now_iso(),
        "sensor": {"name": "Demo sensor", "number": None, "co2": int(max(420, co2)), "temperature": compact_number(temp), "humidity": int(max(20, min(85, humidity))), "timestamp": now_iso()},
        "sensors": [],
        "source": "demo",
        "message": "AIROCO_API_URL is not configured; returning demo values.",
        "raw": None,
    }


def fetch_airoco():
    url = configured_airoco_url()
    if not url:
        return demo_payload()

    request = Request(
        url,
        headers={
            "Accept": "application/json,text/plain;q=0.8,*/*;q=0.5",
            "User-Agent": "ex1-iot-dashboard/1.0",
        },
    )
    timeout = float(os.environ.get("AIROCO_TIMEOUT_SECONDS", "8"))
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read(1024 * 1024)
            charset = response.headers.get_content_charset() or "utf-8"
            text = body.decode(charset, "replace")
            try:
                raw = json.loads(text)
            except ValueError:
                raw = {"text": text}

        normalized = normalize_airoco_payload(raw)
        return {
            "ok": normalized["co2"] is not None,
            "demo": False,
            "co2": normalized["co2"],
            "temperature": normalized["temperature"],
            "humidity": normalized["humidity"],
            "measured_at": normalized["measured_at"],
            "fetched_at": now_iso(),
            "sensor": normalized.get("sensor"),
            "sensors": normalized.get("sensors", []),
            "source": redact_url(url),
            "message": None if normalized["co2"] is not None else "CO2 value was not found in the Airoco response.",
            "raw": normalized["raw"],
        }
    except HTTPError as exc:
        message = "Airoco API returned HTTP {0}".format(exc.code)
    except URLError as exc:
        message = "Airoco API connection failed: {0}".format(exc.reason)
    except Exception as exc:
        message = "Airoco API fetch failed: {0}".format(exc)

    return {
        "ok": False,
        "demo": False,
        "co2": None,
        "temperature": None,
        "humidity": None,
        "measured_at": None,
        "fetched_at": now_iso(),
        "sensor": None,
        "sensors": [],
        "source": redact_url(url),
        "message": message,
        "raw": None,
    }


def cached_co2_payload():
    ttl = float(os.environ.get("AIROCO_CACHE_SECONDS", "20"))
    now = time.time()
    if _CACHE["payload"] is not None and now < _CACHE["expires_at"]:
        payload = dict(_CACHE["payload"])
        payload["cached"] = True
        return payload

    payload = fetch_airoco()
    payload["cached"] = False
    _CACHE["payload"] = payload
    _CACHE["expires_at"] = now + ttl
    return payload



_CAMERA_RUNNING_MSG = "camera running"
_DEFAULT_CAMERA_SOURCE = "/dev/video0" if sys.platform.startswith("linux") else "0"
_CAMERA_OPEN_ERROR_FMT = {
    "darwin": "カメラを開けません (デバイス: {0})。macOS のカメラ権限を確認してください: システム設定 → プライバシーとセキュリティ → カメラ",
}.get(sys.platform, "カメラを開けません。デバイス({0})、接続、権限、CAMERA_SOURCE を確認してください。")


class JetsonCamera:
    def __init__(self):
        self.lock = threading.Lock()
        self.cv2 = None
        self.net = None
        self.np = None
        self.yolo_output_layers = []
        self.backend_name = "cpu"
        self.capture = None
        self.frame_id = 0
        self.last_boxes = []
        self.last_box_scores = []
        self.last_count = 0
        self.last_updated_at = None
        self.message = "camera is stopped."
        self.active = False
        self.source = os.environ.get("CAMERA_SOURCE", os.environ.get("CAMERA_INDEX", _DEFAULT_CAMERA_SOURCE)).strip() or _DEFAULT_CAMERA_SOURCE
        self.width = int(os.environ.get("CAMERA_WIDTH", "640"))
        self.height = int(os.environ.get("CAMERA_HEIGHT", "480"))
        self.last_frame_size = (self.width, self.height)
        self.last_raw_frame = None
        self.stream_fps = float(os.environ.get("CAMERA_STREAM_FPS", "8"))
        self.detect_every = max(1, int(os.environ.get("CAMERA_DETECT_EVERY", "2")))
        _models_dir = os.path.join(BASE_DIR, "models")
        self.yolo_cfg = os.environ.get("CAMERA_YOLO_CFG", os.path.join(_models_dir, "yolov4-tiny.cfg")).strip()
        self.yolo_weights = os.environ.get("CAMERA_YOLO_WEIGHTS", os.path.join(_models_dir, "yolov4-tiny.weights")).strip()
        self.yolo_input_size = max(32, int(os.environ.get("CAMERA_YOLO_INPUT_SIZE", "416")))
        self.min_person_height = max(1, int(os.environ.get("CAMERA_MIN_PERSON_HEIGHT", "56")))
        self.min_person_aspect = float(os.environ.get("CAMERA_MIN_PERSON_ASPECT", "0.2"))
        self.max_person_aspect = float(os.environ.get("CAMERA_MAX_PERSON_ASPECT", "1.3"))
        self.min_person_area_ratio = max(0.0, float(os.environ.get("CAMERA_MIN_PERSON_AREA_RATIO", "0.002")))
        self.nms_iou_threshold = max(0.05, min(0.95, float(os.environ.get("CAMERA_NMS_IOU", "0.35"))))
        self.track_iou_threshold = max(0.05, min(0.95, float(os.environ.get("CAMERA_TRACK_IOU", "0.25"))))
        self.track_smoothing = max(0.0, min(1.0, float(os.environ.get("CAMERA_TRACK_SMOOTHING", "0.65"))))
        self.detection_hold_frames = max(0, int(os.environ.get("CAMERA_DETECTION_HOLD_FRAMES", "2")))
        self.missed_detections = 0
        self.jpeg_quality = int(os.environ.get("CAMERA_JPEG_QUALITY", "82"))
        self.face_detect_enabled = os.environ.get("CAMERA_FACE_DETECT", "0").strip().lower() in ("1", "true", "yes")
        self.face_cascade = None

    def _source_value(self):
        if re.fullmatch(r"\d+", self.source):
            return int(self.source)
        return self.source

    def _load_cv2_locked(self):
        if self.cv2 is not None:
            return True
        try:
            import cv2
        except Exception as exc:
            self.message = "OpenCV を読み込めません: {0}".format(exc)
            return False
        try:
            import numpy as np
        except Exception as exc:
            self.message = "NumPy を読み込めません: {0}".format(exc)
            return False

        if not os.path.isfile(self.yolo_cfg):
            self.message = "yolov4-tiny.cfg をダウンロード中..."
            try:
                _download_file(_YOLO_CFG_URL, self.yolo_cfg)
            except Exception as exc:
                self.message = "yolov4-tiny.cfg のダウンロードに失敗しました: {0}".format(exc)
                return False

        if not os.path.isfile(self.yolo_weights):
            self.message = "yolov4-tiny.weights をダウンロード中 (~23 MB)..."
            try:
                _download_file(_YOLO_WEIGHTS_URL, self.yolo_weights)
            except Exception as exc:
                self.message = "yolov4-tiny.weights のダウンロードに失敗しました: {0}".format(exc)
                return False

        try:
            net = cv2.dnn.readNet(self.yolo_weights, self.yolo_cfg)
        except Exception as exc:
            self.message = "YOLO モデルを読み込めません: {0}".format(exc)
            return False

        backend, target, backend_name = _best_dnn_backend(cv2)
        net.setPreferableBackend(backend)
        net.setPreferableTarget(target)
        self.cv2 = cv2
        self.np = np
        self.net = net
        self.backend_name = backend_name
        self.yolo_output_layers = net.getUnconnectedOutLayersNames()

        if self.face_detect_enabled:
            cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            cascade = cv2.CascadeClassifier(cascade_path)
            self.face_cascade = cascade if not cascade.empty() else None

        return True

    def _open_locked(self):
        if self.capture is not None and self.capture.isOpened():
            return True
        if not self._load_cv2_locked():
            self.active = False
            return False

        source_value = self._source_value()
        if sys.platform.startswith("linux") and hasattr(self.cv2, "CAP_V4L2") and (isinstance(source_value, int) or str(source_value).startswith("/dev/video")):
            capture = self.cv2.VideoCapture(source_value, self.cv2.CAP_V4L2)
        else:
            capture = self.cv2.VideoCapture(source_value)
        if not capture.isOpened():
            self.capture = None
            self.active = False
            self.message = _CAMERA_OPEN_ERROR_FMT.format(self.source)
            return False

        capture.set(self.cv2.CAP_PROP_FRAME_WIDTH, self.width)
        capture.set(self.cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        capture.set(self.cv2.CAP_PROP_FPS, self.stream_fps)
        self.capture = capture
        self.active = True
        self.message = _CAMERA_RUNNING_MSG
        return True

    def release(self):
        with self.lock:
            if self.capture is not None:
                self.capture.release()
            self.capture = None
            self.active = False
            self.last_boxes = []
            self.last_box_scores = []
            self.last_count = 0
            self.last_raw_frame = None
            self.missed_detections = 0
            self.message = "camera is stopped."

    def change_source(self, new_source):
        with self.lock:
            if self.capture is not None:
                self.capture.release()
            self.capture = None
            self.source = new_source.strip() or _DEFAULT_CAMERA_SOURCE
            self.active = False
            self.last_boxes = []
            self.last_box_scores = []
            self.last_count = 0
            self.last_raw_frame = None
            self.missed_detections = 0
            self.message = "camera is stopped."
            return self.status_locked()

    @staticmethod
    def _box_iou(box_a, box_b):
        ax, ay, aw, ah = box_a[:4]
        bx, by, bw, bh = box_b[:4]
        ax2 = ax + aw
        ay2 = ay + ah
        bx2 = bx + bw
        by2 = by + bh

        overlap_x1 = max(ax, bx)
        overlap_y1 = max(ay, by)
        overlap_x2 = min(ax2, bx2)
        overlap_y2 = min(ay2, by2)
        overlap_width = max(0, overlap_x2 - overlap_x1)
        overlap_height = max(0, overlap_y2 - overlap_y1)
        intersection = overlap_width * overlap_height
        if intersection <= 0:
            return 0.0

        union = (aw * ah) + (bw * bh) - intersection
        if union <= 0:
            return 0.0
        return float(intersection) / float(union)

    def _nms_boxes(self, boxes):
        selected = []
        for box in sorted(boxes, key=lambda item: item[4], reverse=True):
            if all(self._box_iou(box, kept) < self.nms_iou_threshold for kept in selected):
                selected.append(box)
        return selected

    def _smooth_boxes_locked(self, boxes):
        if not boxes or not self.last_boxes:
            return boxes

        smoothed = []
        used_previous = set()
        alpha = self.track_smoothing
        for box in boxes:
            best_index = None
            best_iou = 0.0
            for index, previous in enumerate(self.last_boxes):
                if index in used_previous:
                    continue
                iou = self._box_iou(box, previous)
                if iou > best_iou:
                    best_index = index
                    best_iou = iou

            if best_index is not None and best_iou >= self.track_iou_threshold:
                px, py, pw, ph = self.last_boxes[best_index]
                x, y, w, h, score = box
                box = (
                    int(round((px * (1.0 - alpha)) + (x * alpha))),
                    int(round((py * (1.0 - alpha)) + (y * alpha))),
                    int(round((pw * (1.0 - alpha)) + (w * alpha))),
                    int(round((ph * (1.0 - alpha)) + (h * alpha))),
                    score,
                )
                used_previous.add(best_index)
            smoothed.append(box)
        return smoothed

    def _detect_faces_locked(self, frame, person_boxes):
        gray = self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2GRAY)
        gray = self.cv2.equalizeHist(gray)
        faces = self.face_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(30, 30))
        result = []
        for (fx, fy, fw, fh) in (faces if len(faces) > 0 else []):
            cx = fx + fw // 2
            cy = fy + fh // 2
            covered = any(px <= cx <= px + pw and py <= cy <= py + ph for (px, py, pw, ph, _) in person_boxes)
            if not covered:
                result.append((fx, fy, fw, fh, 0.6))
        return result

    def _detect_people_locked(self, frame, threshold):
        np = self.np
        height, width = frame.shape[:2]
        confidence_threshold = max(0.05, min(0.95, float(threshold)))

        blob = self.cv2.dnn.blobFromImage(
            frame, 1.0 / 255.0,
            (self.yolo_input_size, self.yolo_input_size),
            swapRB=True, crop=False,
        )
        self.net.setInput(blob)
        outputs = self.net.forward(self.yolo_output_layers)

        boxes = []
        frame_area = float(width * height)
        min_area = frame_area * self.min_person_area_ratio
        for output in outputs:
            for detection in output:
                scores = detection[5:]
                class_id = int(np.argmax(scores))
                confidence = float(scores[class_id])
                if class_id != 0 or confidence < confidence_threshold:
                    continue
                cx = int(detection[0] * width)
                cy = int(detection[1] * height)
                w = int(detection[2] * width)
                h = int(detection[3] * height)
                x = max(0, cx - w // 2)
                y = max(0, cy - h // 2)
                w = min(width - x, w)
                h = min(height - y, h)
                aspect = float(w) / float(h) if h > 0 else 0.0
                area = float(w * h)
                if h < self.min_person_height or area < min_area:
                    continue
                if aspect < self.min_person_aspect or aspect > self.max_person_aspect:
                    continue
                boxes.append((x, y, w, h, confidence))

        if self.face_detect_enabled and self.face_cascade is not None:
            boxes.extend(self._detect_faces_locked(frame, boxes))

        boxes = self._smooth_boxes_locked(self._nms_boxes(boxes))
        if boxes:
            self.missed_detections = 0
            self.last_boxes = [(x, y, w, h) for (x, y, w, h, _score) in boxes]
            self.last_box_scores = [score for (_x, _y, _w, _h, score) in boxes]
            self.last_count = len(boxes)
            return

        if self.last_boxes and self.missed_detections < self.detection_hold_frames:
            self.missed_detections += 1
            return

        self.last_boxes = []
        self.last_box_scores = []
        self.last_count = 0
        self.missed_detections = 0

    def _draw_overlay_locked(self, frame):
        cv2 = self.cv2
        for index, (x, y, w, h) in enumerate(self.last_boxes):
            if index < len(self.last_box_scores):
                label = "person {0:.2f}".format(self.last_box_scores[index])
            else:
                label = "person"
            (label_width, label_height), _baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.62, 2)
            label_width += 16
            label_height += 16
            cv2.rectangle(frame, (x, y), (x + w, y + h), (32, 211, 186), 3)
            label_y = max(0, y - label_height)
            cv2.rectangle(frame, (x, label_y), (x + label_width, y), (16, 38, 43), -1)
            cv2.putText(frame, label, (x + 8, max(18, y - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (255, 255, 255), 2, cv2.LINE_AA)

        label = "People: {0}".format(self.last_count)
        cv2.rectangle(frame, (14, 14), (190, 58), (16, 38, 43), -1)
        cv2.putText(frame, label, (24, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)


    def cutout_png(self, threshold=0.55):
        with self.lock:
            if self.last_raw_frame is None:
                status = self.status_locked()
                status.update({
                    "ok": False,
                    "message": "カメラ開始後、映像が表示されてから切り取ってください。",
                })
                return None, status

            frame = self.last_raw_frame.copy()
            if not self.last_boxes:
                self._detect_people_locked(frame, threshold)

            if not self.last_boxes:
                status = self.status_locked()
                status.update({
                    "ok": False,
                    "message": "人物を検出できません。カメラの前に全身が入るように立ってください。",
                })
                return None, status

            try:
                import numpy as np
            except Exception as exc:
                status = self.status_locked()
                status.update({"ok": False, "message": "NumPy を読み込めません: {0}".format(exc)})
                return None, status

            cv2 = self.cv2
            frame_height, frame_width = frame.shape[:2]
            x, y, w, h = max(self.last_boxes, key=lambda item: item[2] * item[3])
            pad_x = int(w * 0.20)
            pad_y = int(h * 0.12)
            x0 = max(0, int(x - pad_x))
            y0 = max(0, int(y - pad_y))
            x1 = min(frame_width, int(x + w + pad_x))
            y1 = min(frame_height, int(y + h + pad_y))
            crop = frame[y0:y1, x0:x1].copy()
            if crop.size == 0:
                status = self.status_locked()
                status.update({"ok": False, "message": "人物の切り抜き範囲を作成できません。"})
                return None, status

            crop_height, crop_width = crop.shape[:2]
            alpha = np.full((crop_height, crop_width), 255, dtype=np.uint8)
            rect_x = max(1, int(x - x0))
            rect_y = max(1, int(y - y0))
            rect_w = min(crop_width - rect_x - 1, int(w))
            rect_h = min(crop_height - rect_y - 1, int(h))

            if rect_w > 2 and rect_h > 2:
                try:
                    mask = np.zeros((crop_height, crop_width), dtype=np.uint8)
                    bgd_model = np.zeros((1, 65), np.float64)
                    fgd_model = np.zeros((1, 65), np.float64)
                    cv2.grabCut(crop, mask, (rect_x, rect_y, rect_w, rect_h), bgd_model, fgd_model, 2, cv2.GC_INIT_WITH_RECT)
                    alpha = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
                    kernel = np.ones((3, 3), dtype=np.uint8)
                    alpha = cv2.morphologyEx(alpha, cv2.MORPH_OPEN, kernel, iterations=1)
                    alpha = cv2.GaussianBlur(alpha, (5, 5), 0)
                except Exception:
                    alpha = np.full((crop_height, crop_width), 255, dtype=np.uint8)

            ys, xs = np.where(alpha > 8)
            if len(xs) > 0 and len(ys) > 0:
                trim_x0 = max(0, int(xs.min()) - 4)
                trim_y0 = max(0, int(ys.min()) - 4)
                trim_x1 = min(crop_width, int(xs.max()) + 5)
                trim_y1 = min(crop_height, int(ys.max()) + 5)
                crop = crop[trim_y0:trim_y1, trim_x0:trim_x1]
                alpha = alpha[trim_y0:trim_y1, trim_x0:trim_x1]

            rgba = cv2.cvtColor(crop, cv2.COLOR_BGR2BGRA)
            rgba[:, :, 3] = alpha

            max_height = int(os.environ.get("CUTOUT_MAX_HEIGHT", "420"))
            if rgba.shape[0] > max_height:
                scale = float(max_height) / float(rgba.shape[0])
                rgba = cv2.resize(rgba, (max(1, int(rgba.shape[1] * scale)), max_height), interpolation=cv2.INTER_AREA)

            ok, encoded = cv2.imencode(".png", rgba)
            if not ok:
                status = self.status_locked()
                status.update({"ok": False, "message": "PNG エンコードに失敗しました。"})
                return None, status

            status = self.status_locked()
            status.update({
                "cutout_width": int(rgba.shape[1]),
                "cutout_height": int(rgba.shape[0]),
            })
            return encoded.tobytes(), status

    def read_jpeg(self, threshold=0.55):
        with self.lock:
            if not self._open_locked():
                return None, self.status_locked()

            ok, frame = self.capture.read()
            if not ok or frame is None:
                if self.capture is not None:
                    self.capture.release()
                self.capture = None
                self.active = False
                self.message = "カメラからフレームを取得できません。接続状態を確認してください。"
                return None, self.status_locked()

            self.frame_id += 1
            frame_height, frame_width = frame.shape[:2]
            self.last_frame_size = (frame_width, frame_height)
            if self.frame_id % self.detect_every == 0:
                self._detect_people_locked(frame, threshold)
            self.last_raw_frame = frame.copy()
            self._draw_overlay_locked(frame)
            self.last_updated_at = now_iso()
            self.message = _CAMERA_RUNNING_MSG

            ok, encoded = self.cv2.imencode(".jpg", frame, [int(self.cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality])
            if not ok:
                self.message = "JPEG エンコードに失敗しました。"
                return None, self.status_locked()
            return encoded.tobytes(), self.status_locked()

    def status_locked(self):
        frame_width, frame_height = self.last_frame_size
        return {
            "ok": self.active and self.message == _CAMERA_RUNNING_MSG,
            "active": self.active,
            "count": self.last_count,
            "boxes": [
                {
                    "x": int(x),
                    "y": int(y),
                    "width": int(width),
                    "height": int(height),
                    "center_x": int(x) + (int(width) / 2),
                    "center_y": int(y) + (int(height) / 2),
                    "confidence": round(float(self.last_box_scores[index]), 3) if index < len(self.last_box_scores) else None,
                }
                for index, (x, y, width, height) in enumerate(self.last_boxes)
            ],
            "frame_width": frame_width,
            "frame_height": frame_height,
            "updated_at": self.last_updated_at,
            "message": self.message,
            "source": self.source,
            "detector": "yolov4-tiny",
            "backend": self.backend_name,
            "width": self.width,
            "height": self.height,
            "stream_fps": self.stream_fps,
            "detect_every": self.detect_every,
            "yolo_input_size": self.yolo_input_size,
            "min_person_height": self.min_person_height,
            "nms_iou": self.nms_iou_threshold,
            "face_detect": self.face_detect_enabled and self.face_cascade is not None,
        }

    def status(self):
        if not self.lock.acquire(False):
            frame_width, frame_height = self.last_frame_size
            boxes = list(self.last_boxes)
            scores = list(self.last_box_scores)
            return {
                "ok": self.active and self.message == _CAMERA_RUNNING_MSG,
                "active": self.active,
                "busy": True,
                "count": self.last_count,
                "boxes": [
                    {
                        "x": int(x),
                        "y": int(y),
                        "width": int(width),
                        "height": int(height),
                        "center_x": int(x) + (int(width) / 2),
                        "center_y": int(y) + (int(height) / 2),
                        "confidence": round(float(scores[index]), 3) if index < len(scores) else None,
                    }
                    for index, (x, y, width, height) in enumerate(boxes)
                ],
                "frame_width": frame_width,
                "frame_height": frame_height,
                "updated_at": self.last_updated_at,
                "message": "Camera processing; returning last known vision state.",
                "source": self.source,
                "detector": "yolov4-tiny",
                "backend": self.backend_name,
                "width": self.width,
                "height": self.height,
                "stream_fps": self.stream_fps,
                "detect_every": self.detect_every,
                "yolo_input_size": self.yolo_input_size,
                "min_person_height": self.min_person_height,
                "nms_iou": self.nms_iou_threshold,
            }
        try:
            payload = self.status_locked()
            payload["busy"] = False
            return payload
        finally:
            self.lock.release()


def list_camera_sources():
    sources = []
    if sys.platform.startswith("linux"):
        import glob as _glob
        for dev in sorted(_glob.glob("/dev/video*")):
            sources.append({"value": dev, "label": dev})
    else:
        for i in range(8):
            sources.append({"value": str(i), "label": "カメラ {0}".format(i)})
    if not sources:
        sources = [{"value": str(i), "label": "カメラ {0}".format(i)} for i in range(4)]
    return sources


def get_camera():
    global CAMERA
    if CAMERA is None:
        CAMERA = JetsonCamera()
    return CAMERA

class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "ex1-iot-dashboard/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def send_json(self, payload, status=200):
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def send_png(self, payload):
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def send_static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        relative = os.path.normpath(unquote(path).lstrip("/"))
        if relative.startswith(".."):
            self.send_error(403)
            return
        full_path = os.path.join(STATIC_DIR, relative)
        if not os.path.isfile(full_path):
            self.send_error(404)
            return

        content_type = mimetypes.guess_type(full_path)[0] or "application/octet-stream"
        with open(full_path, "rb") as fp:
            content = fp.read()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def send_mjpeg_frame(self, frame):
        self.wfile.write(b"--frame\r\n")
        self.wfile.write(b"Content-Type: image/jpeg\r\n")
        self.wfile.write("Content-Length: {0}\r\n\r\n".format(len(frame)).encode("ascii"))
        self.wfile.write(frame)
        self.wfile.write(b"\r\n")
        self.wfile.flush()

    def send_camera_stream(self):
        parts = urlsplit(self.path)
        params = dict(parse_qsl(parts.query, keep_blank_values=True))
        threshold = parse_number(params.get("threshold"))
        if threshold is None:
            threshold = 0.55

        camera = get_camera()
        first_frame, status = camera.read_jpeg(threshold)
        if first_frame is None:
            self.send_json(status, 503)
            return

        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.send_mjpeg_frame(first_frame)

        delay = max(0.03, 1.0 / max(1.0, camera.stream_fps))
        while True:
            time.sleep(delay)
            frame, _status = camera.read_jpeg(threshold)
            if frame is None:
                break
            self.send_mjpeg_frame(frame)


    def send_person_cutout(self):
        parts = urlsplit(self.path)
        params = dict(parse_qsl(parts.query, keep_blank_values=True))
        threshold = parse_number(params.get("threshold"))
        if threshold is None:
            threshold = 0.55

        cutout, status = get_camera().cutout_png(threshold)
        if cutout is None:
            self.send_json(status, 503)
            return
        self.send_png(cutout)

    def do_GET(self):
        path = urlsplit(self.path).path
        try:
            if path == "/api/health":
                self.send_json({"ok": True, "time": now_iso()})
            elif path == "/api/co2":
                payload = cached_co2_payload()
                self.send_json(payload, 200 if payload.get("ok") else 502)
            elif path == "/api/vision":
                self.send_json(get_camera().status())
            elif path == "/api/camera/stop":
                get_camera().release()
                self.send_json(get_camera().status())
            elif path == "/api/camera/sources":
                self.send_json({"sources": list_camera_sources()})
            elif path == "/camera.mjpg":
                self.send_camera_stream()
            elif path == "/person-cutout.png":
                self.send_person_cutout()
            else:
                self.send_static(path)
        except BrokenPipeError:
            return
        except Exception:
            traceback.print_exc()
            self.send_json({"ok": False, "message": "Internal server error"}, 500)

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                data = {}

            if path == "/api/camera/source":
                source = str(data.get("source", "")).strip()
                if not source:
                    self.send_json({"ok": False, "message": "source が指定されていません"}, 400)
                    return
                status = get_camera().change_source(source)
                self.send_json(status)
            else:
                self.send_error(404)
        except BrokenPipeError:
            return
        except Exception:
            traceback.print_exc()
            self.send_json({"ok": False, "message": "Internal server error"}, 500)


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True


def main():
    load_env_file(os.path.join(BASE_DIR, ".env"))
    port = int(os.environ.get("PORT", DEFAULT_PORT))
    server = ThreadingHTTPServer(("0.0.0.0", port), DashboardHandler)
    print("Dashboard: http://localhost:{0}".format(port))
    print("Airoco source: {0}".format(redact_url(configured_airoco_url()) or "demo"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dashboard")
    finally:
        if CAMERA is not None:
            CAMERA.release()
        server.server_close()


if __name__ == "__main__":
    main()

