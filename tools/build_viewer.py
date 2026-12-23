"""Builds the track viewer in `viewer` and puts it in the plugin's `bin` folder. Needs Rust (https://rustup.rs) and, on
Windows, its MSVC tools. Run it after any change to the viewer: people who install the plugin get the finished file."""
import os
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.expanduser("~")
cargo = shutil.which("cargo") or os.path.join(HOME, ".cargo", "bin", "cargo.exe")
# nothing else to install beside it, and no folder names of whoever built it inside it
flags = ["-Ctarget-feature=+crt-static", f"--remap-path-prefix={HOME}=~"]
subprocess.run([cargo, "build", "--release", "--locked"], cwd=os.path.join(ROOT, "viewer"), check=True,
               env={**os.environ, "CARGO_ENCODED_RUSTFLAGS": "\x1f".join(flags)})
to = os.path.join(ROOT, "mx-track-builder", "bin", "mxs-view.exe")
os.makedirs(os.path.dirname(to), exist_ok=True)
shutil.copyfile(os.path.join(ROOT, "viewer", "target", "release", "mxs-view.exe"), to)
shutil.copyfile(os.path.join(ROOT, "viewer", "fonts", "OFL.txt"), os.path.join(os.path.dirname(to), "Archivo-OFL.txt"))  # for the font inside it
print(f"{to}: {os.path.getsize(to) / 1e6:.1f} MB")
