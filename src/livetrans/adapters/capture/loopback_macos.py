"""System audio on macOS 13+ via ScreenCaptureKit (PyObjC), excluding this app's own audio.

Needs the Screen Recording permission (System Settings → Privacy & Security) for the terminal / app.
Experimental: written against Apple's API documentation, not yet exercised on a real machine.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator
from typing import Any

import numpy as np

from livetrans.domain.types import AudioChunk
from livetrans.errors import UnsupportedError

CAPTURE_SR = 48_000
TARGET_SR = 16_000


class ScreenCaptureKitLoopback:
    def __init__(self) -> None:
        self._stream: Any = None

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stopCaptureWithCompletionHandler_(lambda err: None)

    async def stream(self) -> AsyncIterator[AudioChunk]:
        import CoreMedia
        import objc
        import ScreenCaptureKit as SCK
        import soxr
        from Foundation import NSObject
        from libdispatch import dispatch_queue_create

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[AudioChunk] = asyncio.Queue(maxsize=200)
        resampler = soxr.ResampleStream(CAPTURE_SR, TARGET_SR, 1, dtype="float32")

        class _AudioOutput(NSObject, protocols=[objc.protocolNamed("SCStreamOutput")]):  # type: ignore[call-arg]
            def stream_didOutputSampleBuffer_ofType_(self, stream: Any, sbuf: Any, kind: int) -> None:
                if kind != SCK.SCStreamOutputTypeAudio:
                    return
                block = CoreMedia.CMSampleBufferGetDataBuffer(sbuf)
                if block is None:
                    return
                length = CoreMedia.CMBlockBufferGetDataLength(block)
                status, data = CoreMedia.CMBlockBufferCopyDataBytes(block, 0, length, None)
                if status != 0 or not data:
                    return
                mono = np.frombuffer(bytes(data), dtype=np.float32)  # channelCount=1 -> mono float32
                out = resampler.resample_chunk(mono)
                if len(out):
                    loop.call_soon_threadsafe(queue.put_nowait, AudioChunk(out, TARGET_SR))

        ready = threading.Event()
        box: dict[str, Any] = {}

        def got_content(content: Any, error: Any) -> None:
            box["content"], box["error"] = content, error
            ready.set()

        SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
            True, False, got_content
        )
        await asyncio.to_thread(ready.wait, 10)
        content = box.get("content")
        if content is None or not content.displays():
            raise UnsupportedError(
                "ScreenCaptureKit unavailable: grant Screen Recording permission "
                f"to this terminal/app ({box.get('error')})."
            )

        display = content.displays()[0]
        content_filter = SCK.SCContentFilter.alloc().initWithDisplay_excludingWindows_(display, [])
        config = SCK.SCStreamConfiguration.alloc().init()
        config.setCapturesAudio_(True)
        config.setExcludesCurrentProcessAudio_(True)  # never hear our own voice-over
        config.setSampleRate_(CAPTURE_SR)
        config.setChannelCount_(1)
        config.setWidth_(2)  # video is required by the API; keep it tiny and slow
        config.setHeight_(2)
        config.setMinimumFrameInterval_(CoreMedia.CMTimeMake(1, 1))

        output = _AudioOutput.alloc().init()
        self._stream = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(
            content_filter, config, None
        )
        ok, err = self._stream.addStreamOutput_type_sampleHandlerQueue_error_(
            output, SCK.SCStreamOutputTypeAudio, dispatch_queue_create(b"livetrans.audio", None), None
        )
        if not ok:
            raise UnsupportedError(f"cannot attach the audio output: {err}")
        self._stream.startCaptureWithCompletionHandler_(lambda e: None)
        try:
            while True:
                yield await queue.get()
        finally:
            self.stop()
