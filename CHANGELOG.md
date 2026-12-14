# CHANGELOG - RUVI AI

All notable changes to this project will be documented in this file.

## [Unreleased] - 2026-08-13
### Added
- Phase 1: Complete project analysis documented in `PROJECT_ANALYSIS.md`.
- Phase 2: Windows Setup Guide created in `WINDOWS_SETUP.md`.
- Phase 3: System Status tracking initiated in `SYSTEM_STATUS.md`.
- Initial codebase structure ported from reference project, retaining required functionalities.

### Fixed
- Fixed UTF-8 BOM encoding issue in `actions/website_builder.py` that caused a `SyntaxError` on startup.

### Changed
- Refactored core modules to reflect the Ruvi AI branding and product identity.
- Centralized LLM logic to support Gemini Live API with OpenRouter fallback.
- Application entry point established via `main.py` and `start_ruvi.bat`.
