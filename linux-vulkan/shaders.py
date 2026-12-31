"""Compile existing native plugin GLSL literals. Never read a title's shader cache."""
from pathlib import Path
import re
import subprocess
import sys

source, compiler, validator = sys.argv[1:]
# Always generate the CMake output last, so a failed validation triggers a retry.
for file, symbol, stage in [
    ('composite', 'kCompositeShader', 'frag'),
    ('object_motion', 'kVertexShader', 'vert'),
    ('object_motion', 'kFragmentShader', 'frag'),
    ('scene_frames', 'kPresentShader', 'frag'),
    ('scene_frames', 'kShader', 'comp'),
    ('scene_frames', 'kFrameShader', 'comp'),
]:
    cpp = (Path(source) / (file + '.cpp')).read_text(encoding='utf-8')
    match, = re.findall(r'constexpr char ' + symbol + r'\[\] = R"glsl\((.*?)\)glsl";', cpp, re.S)
    path = Path(symbol + '.' + stage)
    path.write_text(match, encoding='utf-8')
    for variant in (['offset', ''] if symbol == 'kFragmentShader' else ['']):
        flags = ['-DAT_SAMPLE_OFFSET=1'] if variant else []
        tmp = str(path) + '.tmp'
        subprocess.run([compiler, '-V', '--target-env', 'vulkan1.1', *flags, str(path), '-o', tmp], check=True)
        subprocess.run([validator, '--target-env', 'vulkan1.1', tmp], check=True)
        Path(tmp).replace(str(path) + ('.offset' if variant else '') + '.spv')
        print(f'validated {file}.cpp {symbol} {variant}'.rstrip(), flush=True)
