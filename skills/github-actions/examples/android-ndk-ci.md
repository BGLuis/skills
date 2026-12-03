# Android app with native code: catch compile errors without building the APK

An app whose APK needs an NDK build (C++ or Rust) is expensive to assemble, and most broken PRs fail on a syntax or type error that the compiler finds in seconds.

Measured on [BGLuis/tucaVR](https://github.com/BGLuis/tucaVR) (Kotlin, C++/Vulkan, Rust, FFmpeg), `ubuntu-24.04`, 3 successful runs each, November 2026:

| What ran | Time |
|---|---|
| NDK `-fsyntax-only` on the two Android-only C++ files (step, on PRs) | 8–9 s |
| Job that assembles the APK (push only) | 397–657 s |

The check was added after a namespace error passed PR CI and broke the APK build on the integration branch. The workflow below is a generalization of it: it was **linted, not run**. The `clang++` command was run locally with NDK 28.2 on a valid file and on a broken one.

## Code

```yaml
name: android
on:
  push:
    branches: [main]
  pull_request:
  workflow_dispatch:

permissions: {}

concurrency:
  group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.run_id }}
  cancel-in-progress: true

jobs:
  check:
    name: check
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    permissions:
      contents: read # checkout
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      # Seconds, so it runs first. No Gradle, no linking.
      - name: Check the C++ sources with the NDK compiler
        run: |
          ndk="${ANDROID_NDK_LATEST_HOME:-$ANDROID_NDK_HOME}" # preinstalled on the runner image
          "$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android26-clang++" \
            -std=c++20 -Wall -fsyntax-only -I native/include native/src/*.cpp
      - uses: actions/setup-java@77dd5b2ce225ea11469928ac317850245a74ae78 # v6.2.0
        with:
          distribution: temurin
          java-version: '21'
          cache: gradle
          cache-read-only: ${{ github.ref != 'refs/heads/main' }}
      - run: ./gradlew :app:compileDebugKotlin :app:lintDebug :app:testDebugUnitTest

  # Linking, JNI symbols and packaging are only proven here.
  apk:
    name: apk
    if: github.event_name != 'pull_request'
    needs: check
    runs-on: ubuntu-24.04
    timeout-minutes: 35
    permissions:
      contents: read # checkout
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/setup-java@77dd5b2ce225ea11469928ac317850245a74ae78 # v6.2.0
        with:
          distribution: temurin
          java-version: '21'
          cache: gradle
          cache-read-only: ${{ github.ref != 'refs/heads/main' }}
      - run: ./gradlew :app:assembleDebug
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: app-debug
          path: app/build/outputs/apk/debug/*.apk
          retention-days: 3
          if-no-files-found: error
```

## Adapting it

- **Match the app's compiler.** Use the API level of `minSdk` in the compiler name, the `-std` and the defines of `CMakeLists.txt`, and the NDK version of `ndkVersion`. The image's newest NDK may accept code that the app's NDK rejects. If the pinned version isn't on the image, cache `$ANDROID_HOME/ndk/<version>`.
- **Generated headers** (shaders compiled to SPIR-V, protobuf): write stubs with the same symbols. The check only needs declarations. tucaVR reads the names from `CMakeLists.txt`, so a new shader needs no change here.
- **Headers that come from an AAR** (OpenXR, Oboe): download the AAR once, extract the `prefab/` headers, and cache them by version.
- **Rust**: `rustup target add aarch64-linux-android`, then `cargo check --locked --target aarch64-linux-android`. It needs no NDK unless a dependency compiles C. Crates that bind a C library you build yourself (FFmpeg) need its headers too. If that is too slow for PRs, name in a comment the crates that only the `apk` job compiles.
- **Gradle must not trigger the native build in `check`.** A `preBuild` hook that cross-compiles Rust or FFmpeg makes lint pay for the whole build. Put it behind a property or environment variable (`RUST_BUILD_MODE=skip` in tucaVR).
- **Don't build the same commit twice.** The release workflow can download the APK that the `main` run built for that commit, after checking its signature (`apksigner verify`), and fall back to a full build. It trades the "no cache in a release" isolation of `examples/release-oidc.md` for time: the CI build used caches. Accept it for pre-releases, and build from scratch for stable tags.
- **What PRs still miss**: link errors, missing JNI symbols, R8 rules. If one breaks `main` often, add a label-gated APK build (`references/triggers.md` §2) before making it unconditional.
