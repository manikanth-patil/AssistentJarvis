import os
import shutil
from pathlib import Path

root_dir = Path("D:/kanmani")

# 1. Replace text in files
for path in root_dir.rglob("*"):
    if path.is_file() and path.suffix in [".kt", ".kts", ".xml", ".md", ".properties"]:
        if any(part in path.parts for part in [".git", "app", "build", ".idea", "wakeword_training"]):
            # allow app src, but skip app/build
            if "app" in path.parts and "build" in path.parts:
                continue
        try:
            content = path.read_text(encoding="utf-8")
            if "com.manik.kanmani" in content:
                new_content = content.replace("com.manik.kanmani", "com.manik.jarvis")
                path.write_text(new_content, encoding="utf-8")
                print(f"Updated references in {path.relative_to(root_dir)}")
        except Exception as e:
            print(f"Error reading {path}: {e}")

# 2. Move source directories
src_main_kanmani = root_dir / "app/src/main/java/com/manik/kanmani"
src_main_jarvis = root_dir / "app/src/main/java/com/manik/jarvis"
if src_main_kanmani.exists():
    src_main_jarvis.mkdir(parents=True, exist_ok=True)
    for item in src_main_kanmani.iterdir():
        shutil.move(str(item), str(src_main_jarvis / item.name))
    shutil.rmtree(src_main_kanmani)
    print("Moved main source package to com.manik.jarvis")

src_test_kanmani = root_dir / "app/src/test/java/com/manik/kanmani"
src_test_jarvis = root_dir / "app/src/test/java/com/manik/jarvis"
if src_test_kanmani.exists():
    src_test_jarvis.mkdir(parents=True, exist_ok=True)
    for item in src_test_kanmani.iterdir():
        shutil.move(str(item), str(src_test_jarvis / item.name))
    shutil.rmtree(src_test_kanmani)
    print("Moved test source package to com.manik.jarvis")

src_androidTest_kanmani = root_dir / "app/src/androidTest/java/com/manik/kanmani"
src_androidTest_jarvis = root_dir / "app/src/androidTest/java/com/manik/jarvis"
if src_androidTest_kanmani.exists():
    src_androidTest_jarvis.mkdir(parents=True, exist_ok=True)
    for item in src_androidTest_kanmani.iterdir():
        shutil.move(str(item), str(src_androidTest_jarvis / item.name))
    shutil.rmtree(src_androidTest_kanmani)
    print("Moved androidTest source package to com.manik.jarvis")

print("Migration complete!")
