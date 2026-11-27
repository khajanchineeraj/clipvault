"""Clipboard monitoring service."""

import gi
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf, GLib
import logging
from typing import Optional, Callable
import io

logger = logging.getLogger(__name__)


class ClipboardMonitor:
    """Monitors system clipboard for changes."""

    def __init__(self, on_text: Optional[Callable[[str], None]] = None,
                 on_image: Optional[Callable[[bytes, str], None]] = None,
                 paused: bool = False):
        """Initialize clipboard monitor.
        
        Args:
            on_text: Callback for text content changes
            on_image: Callback for image content changes (data, format)
            paused: Start in paused/incognito mode
        """
        self.on_text = on_text
        self.on_image = on_image
        self.last_text = None
        self.last_image_hash = None
        self.clipboard = None
        self.display = None
        self._monitoring = False
        self.paused = paused
        
        # MIME types that indicate sensitive content (password managers)
        self.sensitive_mime_types = {
            'x-kde-passwordManagerHint',
            'x-kde-password',
            'chromium/x-password',
            'application/x-kde-passwordManagerHint',
        }
    
    def start(self):
        """Start monitoring clipboard."""
        if self._monitoring:
            return
        
        try:
            self.display = Gdk.Display.get_default()
            if not self.display:
                logger.error("No default display found")
                return
            
            self.clipboard = self.display.get_clipboard()
            if not self.clipboard:
                logger.error("No clipboard found")
                return
            
            self._monitoring = True
            self.clipboard.connect('changed', self._on_clipboard_changed)
            logger.info("Clipboard monitoring started")
            
        except Exception as e:
            logger.error(f"Failed to start clipboard monitoring: {e}")
    
    def stop(self):
        """Stop monitoring clipboard."""
        self._monitoring = False
        logger.info("Clipboard monitoring stopped")
    
    def _on_clipboard_changed(self, clipboard):
        """Handle clipboard change event."""
        if not self._monitoring or self.paused:
            return
        
        # Check if clipboard contains password manager hints
        if self._has_password_hint(clipboard):
            logger.info("Skipping password manager content")
            return
        
        # Check for text content
        clipboard.read_text_async(None, self._on_text_read)
    
    def _has_password_hint(self, clipboard) -> bool:
        """Check if clipboard has password manager hints.
        
        Returns:
            True if sensitive MIME types are present
        """
        try:
            formats = clipboard.get_formats()
            if formats:
                mime_types = formats.get_mime_types()
                if mime_types:
                    for mime in mime_types:
                        if any(hint in mime for hint in self.sensitive_mime_types):
                            return True
        except Exception as e:
            logger.debug(f"Could not check MIME types: {e}")
        
        return False
    
    def set_paused(self, paused: bool):
        """Set pause/incognito mode.
        
        Args:
            paused: True to pause monitoring, False to resume
        """
        self.paused = paused
        if paused:
            logger.info("Clipboard monitoring paused (incognito mode)")
        else:
            logger.info("Clipboard monitoring resumed")
    
    def _on_text_read(self, clipboard, result):
        """Handle text read result."""
        try:
            text = clipboard.read_text_finish(result)
            
            if text and text != self.last_text:
                self.last_text = text
                if self.on_text:
                    self.on_text(text)
                logger.debug(f"Text captured: {text[:50]}...")
                return
            
        except Exception as e:
            logger.debug(f"No text content or error: {e}")
        
        # If no text, check for image
        clipboard.read_texture_async(None, self._on_texture_read)
    
    def _on_texture_read(self, clipboard, result):
        """Handle texture/image read result."""
        try:
            texture = clipboard.read_texture_finish(result)
            
            if texture:
                # Convert texture to PNG bytes
                width = texture.get_width()
                height = texture.get_height()
                
                # Download texture data
                data = texture.download(texture.get_format(), texture.get_width() * 4)
                
                # Create pixbuf from data
                pixbuf = GdkPixbuf.Pixbuf.new_from_data(
                    data,
                    GdkPixbuf.Colorspace.RGB,
                    True,  # has_alpha
                    8,     # bits_per_sample
                    width,
                    height,
                    width * 4  # rowstride
                )
                
                # Convert to PNG bytes
                success, buffer = pixbuf.save_to_bufferv('png', [], [])
                
                if success and buffer:
                    # Simple hash to detect duplicates
                    image_hash = hash(bytes(buffer))
                    
                    if image_hash != self.last_image_hash:
                        self.last_image_hash = image_hash
                        if self.on_image:
                            self.on_image(bytes(buffer), 'png')
                        logger.debug(f"Image captured: {len(buffer)} bytes")
                
        except Exception as e:
            logger.debug(f"No image content or error: {e}")
    
    def set_clipboard_text(self, text: str):
        """Set clipboard to text content.
        
        Args:
            text: Text to set
        """
        if not self.clipboard:
            return
        
        self.last_text = text
        self.clipboard.set_content(Gdk.ContentProvider.new_for_value(text))
        logger.debug(f"Set clipboard to text: {text[:50]}...")
    
    def set_clipboard_image(self, image_data: bytes):
        """Set clipboard to image content.
        
        Args:
            image_data: PNG image bytes
        """
        if not self.clipboard:
            return
        
        try:
            # Load image from bytes
            loader = GdkPixbuf.PixbufLoader.new_with_type('png')
            loader.write(image_data)
            loader.close()
            pixbuf = loader.get_pixbuf()
            
            if pixbuf:
                # Create texture from pixbuf
                from gi.repository import Gdk
                texture = Gdk.Texture.new_for_pixbuf(pixbuf)
                
                self.last_image_hash = hash(image_data)
                self.clipboard.set_content(Gdk.ContentProvider.new_for_value(texture))
                logger.debug(f"Set clipboard to image: {len(image_data)} bytes")
                
        except Exception as e:
            logger.error(f"Failed to set clipboard image: {e}")
