import ast
import builtins
import RestrictedPython
from RestrictedPython import compile_restricted, safe_builtins

class SecurePythonRunner:
    """
    A sandbox for executing AI-generated Python code using RestrictedPython.
    This prevents access to system libraries (os, sys, subprocess), network access,
    and dangerous built-ins to ensure safe local task fulfillment.
    """
    
    # Explicitly allowed modules that the AI might legitimately need for math/data analysis
    ALLOWED_IMPORTS = {
        'math',
        'datetime',
        'json',
        're',
        'random',
        'collections'
    }

    def __init__(self):
        # We start with the safe builtins provided by RestrictedPython
        my_builtins = safe_builtins.copy()
        
        def safe_import(name, *args, **kwargs):
            if name not in self.ALLOWED_IMPORTS:
                raise ImportError(f"Importing {name} is not allowed")
            return __import__(name, *args, **kwargs)
            
        my_builtins['__import__'] = safe_import

        self.sandbox_globals = {
            '__builtins__': my_builtins,
            '_getattr_': RestrictedPython.Guards.safer_getattr,
            '_write_': RestrictedPython.Guards.full_write_guard,
            '_print_': RestrictedPython.PrintCollector,
            '_getitem_': lambda obj, idx: obj[idx],
            '_getiter_': lambda obj: iter(obj),
        }

    def _check_imports(self, code_str: str) -> None:
        """Parse the AST to catch any disallowed imports."""
        try:
            tree = ast.parse(code_str)
        except SyntaxError as e:
            raise ValueError(f"Syntax error in generated code: {e}")

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split('.')[0] not in self.ALLOWED_IMPORTS:
                        raise SecurityError(f"Importing '{alias.name}' is strictly prohibited for security reasons.")
            elif isinstance(node, ast.ImportFrom):
                if node.module and node.module.split('.')[0] not in self.ALLOWED_IMPORTS:
                     raise SecurityError(f"Importing from '{node.module}' is strictly prohibited for security reasons.")

    def run(self, code_str: str) -> dict:
        """
        Executes the provided code string safely and returns the resulting namespace.
        Raises SecurityError if a violation is detected.
        """
        # 1. Statically block bad imports via AST
        self._check_imports(code_str)

        # 2. Compile securely with RestrictedPython
        try:
            secured_byte_code = compile_restricted(
                code_str,
                filename="<ai_generated>",
                mode="exec"
            )
        except Exception as e:
            raise ValueError(f"Failed to compile code securely: {e}")

        # 3. Inject allowed modules into locals so the script can use them if it imported them
        sandbox_locals = {}
        for mod_name in self.ALLOWED_IMPORTS:
            try:
                sandbox_locals[mod_name] = __import__(mod_name)
            except ImportError:
                pass

        # 4. Execute
        try:
            exec(secured_byte_code, self.sandbox_globals, sandbox_locals)
            return sandbox_locals
        except Exception as e:
            raise RuntimeError(f"Execution Error: {e}")

class SecurityError(Exception):
    """Raised when the AI attempts a prohibited action."""
    pass
