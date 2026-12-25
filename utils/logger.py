import logging
import os
import sys
import re
from logging.handlers import RotatingFileHandler
from utils.paths import get_data_dir

# Global logger instance
_logger = None

def get_log_dir() -> str:
    log_dir = get_data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return str(log_dir)

class SensitiveDataFormatter(logging.Formatter):
    """Formatter that masks sensitive information like browser cookies."""
    def format(self, record):
        msg = super().format(record)
        # Mask any cookie values if they accidentally get logged
        # --cookies-from-browser is safe, but just in case raw cookies are printed
        msg = re.sub(r'(--cookies\s+)([^\s]+)', r'\1***MASKED***', msg)
        msg = re.sub(r'(cookie\s*[:=]\s*)([^\s;]+)', r'\1***MASKED***', msg, flags=re.IGNORECASE)
        return msg

def setup_logger():
    global _logger
    if _logger is not None:
        return _logger
        
    _logger = logging.getLogger("MediaForge")
    _logger.setLevel(logging.DEBUG)
    
    # Create logs directory
    log_file = os.path.join(get_log_dir(), "app.log")
    
    # Rotating file handler: Max 5MB per file, keep 3 backups
    file_handler = RotatingFileHandler(log_file, maxBytes=5*1024*1024, backupCount=3, encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    
    # Format
    formatter = SensitiveDataFormatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)
    
    _logger.addHandler(file_handler)
    _logger.addHandler(console_handler)
    
    # Setup global exception hook
    def handle_exception(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        _logger.error("Uncaught exception", exc_info=(exc_type, exc_value, exc_traceback))
        
        # Write separate crash log
        try:
            import traceback
            from datetime import datetime
            import platform
            
            crash_time = datetime.now().strftime("%Y%m%d-%H%M%S")
            crash_file = os.path.join(get_log_dir(), f"crash-{crash_time}.txt")
            with open(crash_file, "w", encoding="utf-8") as f:
                f.write("MediaForge Crash Log\n")
                f.write(f"Version: 1.0.0\n")
                f.write(f"Time: {crash_time}\n")
                f.write(f"OS: {platform.system()} {platform.release()} ({platform.architecture()[0]})\n")
                f.write("-" * 40 + "\n")
                traceback.print_exception(exc_type, exc_value, exc_traceback, file=f)
        except Exception:
            pass
            
    sys.excepthook = handle_exception
    
    _logger.info("Application started. Logger initialized.")
    return _logger

def get_logger():
    if _logger is None:
        return setup_logger()
    return _logger

def clear_logs():
    log_file = os.path.join(get_log_dir(), "app.log")
    try:
        if _logger:
            for handler in _logger.handlers:
                handler.flush()
        with open(log_file, 'w', encoding='utf-8') as f:
            f.truncate()
        return True
    except Exception as e:
        print(f"Failed to clear logs: {e}")
        return False
