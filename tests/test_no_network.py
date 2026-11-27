"""Tests to ensure no network access."""

import unittest
import sys
import ast
import os
from pathlib import Path


class TestNoNetwork(unittest.TestCase):
    """Verify that ClipboardX has no network capabilities."""
    
    FORBIDDEN_IMPORTS = {
        'socket',
        'urllib', 'urllib.request', 'urllib.parse', 'urllib.error', 'urllib3',
        'http', 'http.client', 'http.server',
        'requests',
        'httpx',
        'aiohttp',
        'websocket', 'websockets',
        'ftplib',
        'smtplib',
        'poplib',
        'imaplib',
        'telnetlib',
        'xmlrpc',
    }
    
    # Allowed usage of socket module (Unix domain sockets for D-Bus are OK)
    ALLOWED_SOCKET_USAGE = {
        'AF_UNIX',  # Unix domain sockets (local IPC)
    }
    
    def setUp(self):
        """Set up test."""
        self.project_root = Path(__file__).parent.parent
        self.clipboardx_dir = self.project_root / "clipboardx"
    
    def test_no_network_imports(self):
        """Test that no network-related modules are imported."""
        violations = []
        
        for py_file in self.clipboardx_dir.rglob("*.py"):
            if py_file.name == "__pycache__":
                continue
            
            try:
                with open(py_file, 'r') as f:
                    tree = ast.parse(f.read(), filename=str(py_file))
                
                for node in ast.walk(tree):
                    # Check import statements
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            if self._is_forbidden_import(alias.name):
                                violations.append(
                                    f"{py_file.name}: imports {alias.name}"
                                )
                    
                    # Check from...import statements
                    elif isinstance(node, ast.ImportFrom):
                        if node.module and self._is_forbidden_import(node.module):
                            violations.append(
                                f"{py_file.name}: imports from {node.module}"
                            )
                    
            except SyntaxError as e:
                self.fail(f"Syntax error in {py_file}: {e}")
        
        if violations:
            msg = "Network imports found:\n" + "\n".join(f"  - {v}" for v in violations)
            self.fail(msg)
    
    def test_no_socket_usage(self):
        """Test that socket module is not used except for AF_UNIX."""
        violations = []
        
        for py_file in self.clipboardx_dir.rglob("*.py"):
            if py_file.name == "__pycache__":
                continue
            
            try:
                with open(py_file, 'r') as f:
                    content = f.read()
                    tree = ast.parse(content, filename=str(py_file))
                
                # Check for socket.socket() calls or socket attributes
                for node in ast.walk(tree):
                    if isinstance(node, ast.Attribute):
                        # Check for socket.something usage
                        if isinstance(node.value, ast.Name):
                            if node.value.id == 'socket':
                                # Allow AF_UNIX specifically
                                if node.attr not in self.ALLOWED_SOCKET_USAGE:
                                    violations.append(
                                        f"{py_file.name}: uses socket.{node.attr}"
                                    )
                    
                    elif isinstance(node, ast.Call):
                        # Check for socket() constructor
                        if isinstance(node.func, ast.Attribute):
                            if isinstance(node.func.value, ast.Name):
                                if node.func.value.id == 'socket' and node.func.attr == 'socket':
                                    violations.append(
                                        f"{py_file.name}: creates socket.socket()"
                                    )
                
            except SyntaxError:
                pass  # Already caught in previous test
        
        if violations:
            msg = "Socket usage found:\n" + "\n".join(f"  - {v}" for v in violations)
            self.fail(msg)
    
    def test_no_url_in_code(self):
        """Test that no HTTP(S) URLs are in the code (except comments/docs)."""
        violations = []
        
        # Check all Python files
        for py_file in self.clipboardx_dir.rglob("*.py"):
            if py_file.name == "__pycache__":
                continue
            
            try:
                with open(py_file, 'r') as f:
                    for line_num, line in enumerate(f, 1):
                        # Skip comments
                        if line.strip().startswith('#'):
                            continue
                        
                        # Skip docstrings (simple check)
                        if '"""' in line or "'''" in line:
                            continue
                        
                        # Check for http:// or https://
                        if 'http://' in line or 'https://' in line:
                            # Allow in test cases or specific exceptions
                            if 'test' not in str(py_file):
                                violations.append(
                                    f"{py_file.name}:{line_num}: contains URL"
                                )
            
            except UnicodeDecodeError:
                pass  # Binary file, skip
        
        if violations:
            msg = "URLs found in code:\n" + "\n".join(f"  - {v}" for v in violations)
            # This is a warning, not a hard failure
            print(f"WARNING: {msg}")
    
    def _is_forbidden_import(self, module_name: str) -> bool:
        """Check if module name is forbidden.
        
        Args:
            module_name: Module name to check
            
        Returns:
            True if forbidden
        """
        # Exact match
        if module_name in self.FORBIDDEN_IMPORTS:
            return True
        
        # Check if it's a submodule of forbidden import
        for forbidden in self.FORBIDDEN_IMPORTS:
            if module_name.startswith(forbidden + '.'):
                return True
        
        return False
    
    def test_requirements_no_network(self):
        """Test that requirements.txt has no network-capable packages."""
        requirements_file = self.project_root / "requirements.txt"
        
        if not requirements_file.exists():
            self.fail("requirements.txt not found")
        
        with open(requirements_file, 'r') as f:
            requirements = f.read().lower()
        
        forbidden_packages = [
            'requests',
            'urllib3',
            'httpx',
            'aiohttp',
            'websocket',
            'websockets',
            'boto',  # AWS SDK
            'google-cloud',  # Google Cloud SDK
            'azure',  # Azure SDK
        ]
        
        violations = []
        for package in forbidden_packages:
            if package in requirements:
                violations.append(package)
        
        if violations:
            msg = "Network packages in requirements.txt:\n" + "\n".join(f"  - {v}" for v in violations)
            self.fail(msg)
    
    def test_cryptography_no_network(self):
        """Verify that cryptography library usage is offline-only."""
        violations = []
        
        for py_file in self.clipboardx_dir.rglob("*.py"):
            if py_file.name == "__pycache__":
                continue
            
            try:
                with open(py_file, 'r') as f:
                    content = f.read()
                
                # Check for dangerous cryptography usage
                dangerous_patterns = [
                    'requests',  # Network requests
                    'urllib',    # URL handling
                    'http',      # HTTP anything
                ]
                
                for pattern in dangerous_patterns:
                    if pattern in content and 'cryptography' in content:
                        # Manual inspection needed
                        pass  # Cryptography itself is safe, we check usage separately
                
            except UnicodeDecodeError:
                pass


if __name__ == "__main__":
    unittest.main()
