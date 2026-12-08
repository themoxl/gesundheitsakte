"""Imaging module (plan.md phase 6): own DICOM import (ZIP, folder, CD/DICOMDIR, CLI), persistent index,
server-side decoding to float32 frames, thumbnails, notes per slice, AI source basket with egress preview.

The rendering logic is ported from DICOM-Viewer (``Viewer/imaging.py``, ``study_context.py``): frames are
decoded on the server (modality LUT applied, float32), windowing happens in the browser.
"""
