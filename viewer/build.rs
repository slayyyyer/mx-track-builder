//! Windows' video maker is loaded when first used: some editions of Windows come without it, and the rest still works.
fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    for lib in ["mfplat.dll", "mfreadwrite.dll"] {
        println!("cargo:rustc-link-arg=/DELAYLOAD:{lib}");
    }
    println!("cargo:rustc-link-arg=delayimp.lib");
}
