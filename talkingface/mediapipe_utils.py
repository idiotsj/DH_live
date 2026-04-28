import os
import numpy as np
import cv2
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python.vision import (
    FaceDetector, FaceDetectorOptions,
    FaceLandmarker, FaceLandmarkerOptions, RunningMode
)

_MODEL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mediapipe_models")
_FACE_DETECTOR_MODEL = os.path.join(_MODEL_DIR, "face_detector_short_range.tflite")
_FACE_LANDMARKER_MODEL = os.path.join(_MODEL_DIR, "face_landmarker_v2.task")


def detect_face_mesh(frames):
    options = FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=_FACE_LANDMARKER_MODEL),
        running_mode=RunningMode.IMAGE,
        num_faces=1,
        min_face_detection_confidence=0.5)
    landmarker = FaceLandmarker.create_from_options(options)
    pts_3d = np.zeros([len(frames), 478, 3])
    for frame_index, frame in enumerate(frames):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        results = landmarker.detect(mp_image)
        if results.face_landmarks:
            image_height, image_width = frame.shape[:2]
            for index_, landmark in enumerate(results.face_landmarks[0]):
                pts_3d[frame_index, index_] = np.array([
                    landmark.x * image_width,
                    landmark.y * image_height,
                    landmark.z * image_width])
        else:
            break
    landmarker.close()
    return pts_3d


def detect_face(frames):
    options = FaceDetectorOptions(
        base_options=BaseOptions(model_asset_path=_FACE_DETECTOR_MODEL),
        min_detection_confidence=0.5)
    detector = FaceDetector.create_from_options(options)
    rect_2d = np.zeros([len(frames), 4])
    for frame_index, frame in enumerate(frames):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        results = detector.detect(mp_image)
        if not results.detections or len(results.detections) > 1:
            break
        h, w = frame.shape[:2]
        bbox = results.detections[0].bounding_box
        rect_2d[frame_index] = np.array([
            bbox.origin_x / w, (bbox.origin_x + bbox.width) / w,
            bbox.origin_y / h, (bbox.origin_y + bbox.height) / h])
    detector.close()
    return rect_2d