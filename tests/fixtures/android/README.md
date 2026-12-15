# ASC acceptance APK

An original, Apache-2.0 test app under this repository's license. It has no external
application dependencies, network permissions, credentials, or business data. The one
screen displays a fixed marker. CI analyzes the APK statically; no emulator is needed.

## Build

Use JDK 17, Gradle 8.13, Android SDK platform 35, and Build Tools 35.0.0.
The Android Gradle Plugin version is pinned to 8.9.2 in `build.gradle`.
Set `ANDROID_HOME` to your SDK installation, then run from the repository root:

```bash
sdkmanager "platforms;android-35" "build-tools;35.0.0"
gradle --no-daemon -p tests/fixtures/android :app:assembleDebug :complex:assembleRelease
node native/check.mjs tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk
```

The APK is generated locally. CI uploads `acceptance-apk` for both Linux and Windows.
Debug signing keys and ZIP timestamps may differ between builds. Compare checksums
only when both runs used the same APK.

## Expected evidence

- Manifest package: `org.example.droidascfixture`; no requested permissions.
- DEX classes: `MainActivity`, `Probe`, and the Android-generated `R` in that package,
  plus default-package `Login` and hierarchy classes for exact-name and direct-relation checks.
- Pinned debug build layout: generated `R` in `classes.dex`; app classes in `classes2.dex`.
- Decompiled `Probe`: `marker`, `visits`, and `ASC_FIXTURE_MARKER_v1`.
- String reference: the marker in `Probe.marker`.
- Type reference: `Probe` in `MainActivity.onCreate`.
- Method reference: `Probe.marker` called by `Probe.describe`.
- Field reference: `Probe.visits` accessed by `Probe.marker`.
- Default-package method/field queries: `Login` and `LLogin;` return the same nonempty hits;
  a fuzzy `Log` pattern still matches them.
