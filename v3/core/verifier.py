"""
Verifier — checks whether a tool result matched the expected outcome.

Keeps it simple: looks at success flags and error keys in the result dict.
Visual verification (OCR diff) is done inline in the Planner when needed.
"""


class Verifier:

    @staticmethod
    def verify(expect: str, result: dict) -> bool:
        """
        Returns True if the step succeeded.
        `expect` is a human-readable description of what should have happened.
        """
        if not isinstance(result, dict):
            return False

        if "error" in result and result["error"]:
            return False

        # Explicit success flag
        if "success" in result:
            return bool(result["success"])

        # Implicit: no error key present → assume ok
        return True
