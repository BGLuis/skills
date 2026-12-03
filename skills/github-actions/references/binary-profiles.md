# Build profiles: fast in CI, small and fast in the release

Read this when a project ships a binary and either the build is slow or the binary is large. Two goals pull in opposite directions: CI wants a short compile, users want a small and fast binary. Use **one profile per goal**, not one compromise.

Sources: [Cargo profiles](https://doc.rust-lang.org/cargo/reference/profiles.html). Measurements: [kwati#127](https://github.com/BGLuis/kwati/pull/127) (open when read, 2026-12-03), [tucaVR#278](https://github.com/BGLuis/tucaVR/pull/278), and comments in the workflows of xerj and herdr.

## 1. Rust: three profiles

```toml
# PR builds and tests: backtraces keep file and line, without full type information to generate and link.
[profile.dev]
debug = "line-tables-only"

# Only when the tests need optimized code (heavy numeric work, timing-sensitive suites).
[profile.ci]
inherits = "release"
lto = false
codegen-units = 16

# What users download. Built only by the release workflow: cargo build --profile dist
[profile.dist]
inherits = "release"
lto = "fat"
codegen-units = 1
strip = "symbols"
```

- **`dist` is separate from `release`** so that `cargo run --release` and CI stay fast. On kwati the fat LTO build took about 10.7 min on a 16-core machine, and a hosted runner has 4 vCPUs: raise `timeout-minutes`. The output goes to `target/<triple>/dist/`.
- **Never run tests with fat LTO.** Every test binary is linked with whole-program optimization. In xerj that was 76 of the 78 minutes of the test step, and the tests themselves took 1m52s. They moved to a profile without it.
- `[profile.dev.package.<crate>] opt-level = 2` for decoders, crypto or layout crates that are unusable at `opt-level = 0`. They compile once and stay in the cache. It slows the cold build.
- Changing a profile invalidates the cached `target/`. Change it on the default branch first, or the PR measures a cold build.

## 2. What each option costs

| Option | Gain | Cost or risk |
|---|---|---|
| `strip = "symbols"` | size, for free | no symbol names in crash reports. Keep the debug file as a private artifact if you symbolicate crashes |
| `lto = "thin"` | size and speed | longer link. The usual first step |
| `lto = "fat"` + `codegen-units = 1` | a little more of both | several times the build time |
| `panic = "abort"` | size | **breaks `catch_unwind`**. Search the code and the dependencies for it first: kwati needs it so that a corrupt image costs one thumbnail and not the app |
| `opt-level = "s"` / `"z"` | size | can be much slower in hot code. Measure the hot path, not only the size |
| Fewer dependency features (`default-features = false`) and unused dependencies removed | size **and** compile time | none, if the tests cover what you use. Try it before the options above |

Measured on kwati (Linux x64, a GUI app):

| Build | Size | Speed of the thumbnail benchmark |
|---|---|---|
| `release` | 65 MB | baseline |
| `dist` as above | **38.5 MB** | no slowdown (±13%, run-to-run noise) |
| `dist` + `opt-level = "s"` | 27 MB | SVG about 3× slower: rejected |

## 3. Native libraries and Android

From tucaVR, where Rust, C++ and FFmpeg go into one APK. The PR records host tests and symbol checks, and no test on the device:

| Change | Result |
|---|---|
| Rust: thin LTO, `codegen-units = 1`, `panic = "abort"`, `strip`, minimal `ffmpeg-next` features, unused `tokio` removed | `libbridge.so` −24.2% |
| FFmpeg configured without encoders, muxers, filters, devices and programs | `libavcodec` −14.0%, `libavformat` −32.6%, `libavfilter` and `libavdevice` gone |
| C++: `-ffunction-sections -fdata-sections -fvisibility=hidden -flto=thin`, linked with `-Wl,--gc-sections -Wl,--icf=safe` | −9.9% |
| **The whole release APK** | **−4.9%**: assets dominated it |

- **Measure what the user downloads** before tuning a library. A 24% smaller `.so` was 5% of the APK. Look at assets first (`apkanalyzer`, `unzip -lv`).
- Hidden visibility and section garbage collection can drop a symbol that is only looked up at run time. Check the exported JNI symbols with `llvm-nm -D` after the change.
- Put the script that configures the native build in the cache key, or CI keeps serving the old libraries.

## 4. Other stacks

| Stack | Release | Note |
|---|---|---|
| Go | `go build -trimpath -ldflags='-s -w'` | drops the symbol table and DWARF. Panics still print file and line |
| C/C++ | `-O2 -flto=thin` + section garbage collection, `strip` | keep `ccache`/`sccache` for CI: `actions/cache/restore` + `save` on the default branch only, and a size limit (`CCACHE_MAXSIZE`) |
| Android (Kotlin) | R8 with resource shrinking on release builds | test the shrunk build: R8 only runs there |

UPX and other packers are not worth it: slower start, more memory, and antivirus false positives.

## 5. Prove it

1. Record size (`stat -c %s`), build time and one benchmark of a hot path, before and after, on the same machine.
2. Change one option at a time. Keep it only if the number that matters moved.
3. Run the packaged binary (`examples/binary-app.md`): LTO, stripping and `panic` settings change behavior that debug tests never see.
4. Write the rejected options and their numbers in the PR, so nobody tries them again.
