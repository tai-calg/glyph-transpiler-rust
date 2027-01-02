"""Resolve native SHA256 linking conservatively, including static dependencies.

A static libcrypto archive alone does not prove it can link: OpenSSL may
require zlib, zstd, pthread or other libraries from its build configuration.
Use the toolchain's exact archive and pkg-config metadata when available,
then link a probe for the four SHA256 entry points used by Glyph. Never run
the probe. Shared linking remains the fallback, with truthful metadata.
"""
from pathlib import Path
import shlex
import shutil
import subprocess

_PROBE = r"""#include <openssl/sha.h>
int main(int argc, char **argv) {
    unsigned char out[SHA256_DIGEST_LENGTH];
    SHA256_CTX ctx;
    SHA256_Init(&ctx);
    SHA256_Update(&ctx, argv[0], argc);
    SHA256_Final(out, &ctx);
    return SHA256(reinterpret_cast<const unsigned char*>(argv[0]), argc, out) ? out[0] : 1;
}
"""


def crypto_link_flags(cc, directory, *, shared=False):
    """Return (link flags, linkage label) for the actual compiler."""
    dynamic = (['-lcrypto'], 'shared')
    if shared:
        return dynamic
    try:
        archive = Path(subprocess.run(
            [cc, '-print-file-name=libcrypto.a'], check=True,
            capture_output=True, text=True, timeout=10
        ).stdout.strip())
        if not archive.is_absolute() or not archive.is_file():
            return dynamic
    except (OSError, subprocess.SubprocessError):
        return dynamic

    flags = [str(archive)]
    pkg = shutil.which('pkg-config')
    if pkg:
        try:
            metadata = shlex.split(subprocess.run(
                [pkg, '--static', '--libs', 'libcrypto'], check=True,
                capture_output=True, text=True, timeout=10
            ).stdout)
            # Use the specific archive reported by this compiler, not an
            # ambiguous -lcrypto resolved from another search directory.
            if metadata.count('-lcrypto') == 1:
                flags = [str(archive) if f == '-lcrypto' else f for f in metadata]
        except (ValueError, OSError, subprocess.SubprocessError):
            pass

    try:
        r = subprocess.run(
            [cc, '-Wno-deprecated-declarations', '-x', 'c++', '-',
             '-x', 'none', '-o', str(Path(directory) / 'crypto-link-probe'),
             *flags], input=_PROBE, text=True, capture_output=True, timeout=30
        )
        if r.returncode == 0:
            return flags, 'static-sha'
    except (OSError, subprocess.SubprocessError):
        pass
    return dynamic
