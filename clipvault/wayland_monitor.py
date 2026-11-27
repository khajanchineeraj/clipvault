"""Wayland clipboard monitoring using wl-clipboard."""

import subprocess
import logging
import threading
import os
from typing import Optional, Callable

logger = logging.getLogger(__name__)


class WaylandClipboardMonitor:
    """Monitors clipboard on Wayland using wl-paste --watch."""
    
    def __init__(self, on_text: Optional[Callable[[str], None]] = None,
                 on_image: Optional[Callable[[bytes, str], None]] = None):
        """Initialize Wayland clipboard monitor.
        
        Args:
            on_text: Callback for text content changes
            on_image: Callback for image content changes (data, format)
        """
        self.on_text = on_text
        self.on_image = on_image
        self.last_text = None
        self.last_image_hash = None
        self._monitoring = False
        self._text_process = None
        self._image_process = None
        self._text_thread = None
        self._image_thread = None
        self.paused = False
    
    def start(self):
        """Start monitoring clipboard."""
        if self._monitoring:
            return
        
        # Check if wl-paste is available
        if not self._check_wl_paste():
            raise RuntimeError("wl-paste not found. Install wl-clipboard package.")
        
        self._monitoring = True
        
        # Start text monitoring thread
        self._text_thread = threading.Thread(target=self._monitor_text, daemon=True)
        self._text_thread.start()
        
        # Start image monitoring thread
        self._image_thread = threading.Thread(target=self._monitor_image, daemon=True)
        self._image_thread.start()
        
        logger.info("Wayland clipboard monitoring started")
    
    def stop(self):
        """Stop monitoring clipboard."""
        self._monitoring = False
        
        # Stop processes
        if self._text_process:
            self._text_process.terminate()
            self._text_process.wait()
        
        if self._image_process:
            self._image_process.terminate()
            self._image_process.wait()
        
        logger.info("Wayland clipboard monitoring stopped")
    
    def _check_wl_paste(self) -> bool:
        """Check if wl-paste is available.
        
        Returns:
            True if wl-paste is found
        """
        try:
            subprocess.run(['wl-paste', '--version'], 
                         capture_output=True, check=True)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False
    
    def _monitor_text(self):
        """Monitor text clipboard changes using wl-paste --watch."""
        while self._monitoring:
            try:
                # wl-paste -w runs command on each clipboard change
                # We read from stdin which wl-paste provides
                self._text_process = subprocess.Popen(
                    ['wl-paste', '--watch', 'cat'],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=False  # Binary mode to handle encoding ourselves
                )
                
                for line in self._text_process.stdout:
                    if not self._monitoring or self.paused:
                        break
                    
                    try:
                        # Decode as UTF-8, ignore errors
                        text = line.decode('utf-8', errors='ignore').strip()
                        
                        if text and text != self.last_text:
                            self.last_text = text
                            if self.on_text:
                                self.on_text(text)
                            logger.debug(f"Text captured: {text[:50]}...")
                    
                    except Exception as e:
                        logger.debug(f"Error processing text: {e}")
                
            except Exception as e:
                logger.error(f"Text monitoring error: {e}")
                if self._monitoring:
                    # Restart after error
                    import time
                    time.sleep(1)
    
    def _monitor_image(self):
        """Monitor image clipboard changes using wl-paste --watch."""
        while self._monitoring:
            try:
                # Monitor for image/png MIME type
                self._image_process = subprocess.Popen(
                    ['wl-paste', '--type', 'image/png', '--watch', 'cat'],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE
                )
                
                # Read image data
                image_data = b''
                for chunk in iter(lambda: self._image_process.stdout.read(4096), b''):
                    if not self._monitoring or self.paused:
                        break
                    image_data += chunk
                
                if image_data:
                    image_hash = hash(image_data)
                    
                    if image_hash != self.last_image_hash:
                        self.last_image_hash = image_hash
                        if self.on_image:
                            self.on_image(image_data, 'png')
                        logger.debug(f"Image captured: {len(image_data)} bytes")
                
            except Exception as e:
                logger.debug(f"Image monitoring error: {e}")
                if self._monitoring:
                    # Restart after error
                    import time
                    time.sleep(1)
    
    def set_paused(self, paused: bool):
        """Set pause/incognito mode.
        
        Args:
            paused: True to pause monitoring, False to resume
        """
        self.paused = paused
        if paused:
            logger.info("Wayland clipboard monitoring paused (incognito mode)")
        else:
            logger.info("Wayland clipboard monitoring resumed")
    
    def set_clipboard_text(self, text: str):
        """Set clipboard to text content.
        
        Args:
            text: Text to set
        """
        try:
            self.last_text = text
            subprocess.run(['wl-copy'], input=text.encode(), check=True)
            logger.debug(f"Set clipboard to text: {text[:50]}...")
        except Exception as e:
            logger.error(f"Failed to set clipboard text: {e}")
    
    def set_clipboard_image(self, image_data: bytes):
        """Set clipboard to image content.
        
        Args:
            image_data: PNG image bytes
        """
        try:
            self.last_image_hash = hash(image_data)
            subprocess.run(['wl-copy', '--type', 'image/png'], 
                         input=image_data, check=True)
            logger.debug(f"Set clipboard to image: {len(image_data)} bytes")
        except Exception as e:
            logger.error(f"Failed to set clipboard image: {e}")


def is_wayland() -> bool:
    """Detect if running on Wayland.
    
    Returns:
        True if Wayland session detected
    """
    # Check common Wayland environment variables
    wayland_display = os.environ.get('WAYLAND_DISPLAY')
    xdg_session_type = os.environ.get('XDG_SESSION_TYPE', '').lower()
    
    return bool(wayland_display) or xdg_session_type == 'wayland'
