"""Background daemon for clipboard monitoring."""

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import GLib, Gio
import logging
import signal
import sys
from pathlib import Path
from .storage import ClipboardStorage
from .monitor import ClipboardMonitor
from .gui import ClipVaultApp
from .crypto import CryptoManager, get_keyring_manager
from .secrets import SecretDetector
from .wayland_monitor import WaylandClipboardMonitor, is_wayland

logger = logging.getLogger(__name__)


class ClipVaultDaemon:
    """Background daemon that monitors clipboard and manages GUI."""
    
    def __init__(self):
        """Initialize daemon."""
        # Initialize encryption
        self.crypto = CryptoManager()
        self.keyring = get_keyring_manager()
        
        # Try to retrieve existing encryption key
        key = self.keyring.retrieve_key()
        if key is None:
            # Generate and store new key
            logger.info("Generating new encryption key")
            key = self.crypto.generate_key()
            if not self.keyring.store_key(key):
                logger.error("Failed to store encryption key")
                raise RuntimeError("Could not initialize secure key storage")
        
        self.crypto.set_key(key)
        
        # Initialize storage with encryption
        self.storage = ClipboardStorage(crypto_manager=self.crypto)
        
        # Initialize secret detector
        self.secret_detector = SecretDetector()
        
        # Initialize appropriate clipboard monitor based on session type
        if is_wayland():
            logger.info("Detected Wayland session, using wl-clipboard monitor")
            try:
                self.monitor = WaylandClipboardMonitor(
                    on_text=self._on_text_captured,
                    on_image=self._on_image_captured
                )
                self.monitor_type = "wayland"
            except RuntimeError as e:
                logger.warning(f"Wayland monitor unavailable: {e}")
                logger.info("Falling back to GTK monitor (limited background capture)")
                self.monitor = ClipboardMonitor(
                    on_text=self._on_text_captured,
                    on_image=self._on_image_captured
                )
                self.monitor_type = "gtk-fallback"
        else:
            logger.info("Detected X11 session, using GTK monitor")
            self.monitor = ClipboardMonitor(
                on_text=self._on_text_captured,
                on_image=self._on_image_captured
            )
            self.monitor_type = "x11"
        
        # Initialize GUI
        self.app = ClipVaultApp(self.storage, self.monitor, self.secret_detector)
        
        # Set up signal handlers
        signal.signal(signal.SIGTERM, self._handle_signal)
        signal.signal(signal.SIGINT, self._handle_signal)
        
        # Create PID file
        self.pid_file = Path.home() / ".local" / "share" / "clipvault" / "daemon.pid"
        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        
        logger.info("ClipVault daemon initialized")
    
    def _on_text_captured(self, text: str):
        """Handle captured text."""
        try:
            # Check if text is sensitive
            is_sensitive, reason = self.secret_detector.is_sensitive(text)
            if is_sensitive:
                logger.info(f"Captured sensitive text ({reason})")
            
            added = self.storage.add_text(text, marked_sensitive=False)  # Auto-detection, not marked
            if added:
                safe_preview = self.secret_detector.get_safe_notification_text(text, is_sensitive)
                logger.info(f"Captured text: {safe_preview}")
        except Exception as e:
            logger.error(f"Failed to store text: {e}")
    
    def _on_image_captured(self, data: bytes, format: str):
        """Handle captured image."""
        try:
            added = self.storage.add_image(data, format)
            if added:
                logger.info(f"Captured image: {len(data)} bytes, format={format}")
        except Exception as e:
            logger.error(f"Failed to store image: {e}")
    
    def _handle_signal(self, signum, frame):
        """Handle termination signals."""
        logger.info(f"Received signal {signum}, shutting down...")
        self.stop()
        sys.exit(0)
    
    def start(self):
        """Start the daemon."""
        try:
            # Write PID file
            with open(self.pid_file, 'w') as f:
                f.write(str(GLib.getpid()))
            
            # Start clipboard monitoring
            self.monitor.start()
            
            logger.info("ClipVault daemon started")
            
            # Run GTK application (this will keep the daemon alive)
            # The app stays hidden until activated
            self.app.run(None)
            
        except Exception as e:
            logger.error(f"Daemon failed: {e}")
            raise
        finally:
            self.stop()
    
    def stop(self):
        """Stop the daemon."""
        logger.info("Stopping daemon...")
        
        self.monitor.stop()
        
        # Secure clear of encryption key
        self.crypto.secure_clear()
        
        # Remove PID file
        if self.pid_file.exists():
            self.pid_file.unlink()
        
        logger.info("Daemon stopped")


def main():
    """Main entry point for daemon."""
    # Set up logging
    log_dir = Path.home() / ".local" / "share" / "clipvault"
    log_dir.mkdir(parents=True, exist_ok=True)
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_dir / "daemon.log"),
            logging.StreamHandler()
        ]
    )
    
    daemon = ClipVaultDaemon()
    daemon.start()


if __name__ == "__main__":
    main()
