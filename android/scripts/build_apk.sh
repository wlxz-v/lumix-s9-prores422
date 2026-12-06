#!/usr/bin/env bash
set -euo pipefail

PROJ="D:/DSH/work/lumix-s9-prores422/android"
cd "$PROJ"

export JAVA_HOME='D:\DSH\android-tools\jdk-17.0.2'
export ANDROID_HOME='D:\DSH\android-sdk'
export ANDROID_SDK_ROOT='D:\DSH\android-sdk'
export MSYS_NO_PATHCONV=1

JDK='D:/DSH/android-tools/jdk-17.0.2'
ANDROID_JAR='D:/DSH/android-sdk/platforms/android-35/android.jar'
BT='D:/DSH/android-sdk/build-tools/34.0.0'
AAPT2="$BT/aapt2.exe"
ZIPALIGN="$BT/zipalign.exe"
D8_JAR="$BT/lib/d8.jar"
SIGN_JAR="$BT/lib/apksigner.jar"
JAVAC="$JDK/bin/javac.exe"
JAVA="$JDK/bin/java.exe"
KEYTOOL="$JDK/bin/keytool.exe"
GC="/c/Users/无界15X/.gradle/caches/modules-2/files-2.1"

B="$PROJ/.build-apk"
rm -rf "$B"
mkdir -p "$B/gen" "$B/classes" "$B/dex" "$B/out" "$B/lib"

echo "== [1/9] stage kotlin compiler + deps =="
cp "$GC/org.jetbrains.kotlin/kotlin-compiler-embeddable/2.0.20/244b603e8c729f98baaf9088d90b5b9350c68af8/kotlin-compiler-embeddable-2.0.20.jar" "$B/lib/"
cp "$GC/org.jetbrains.kotlin/kotlin-stdlib/2.0.20/7388d355f7cceb002cd387ccb7ab3850e4e0a07f/kotlin-stdlib-2.0.20.jar" "$B/lib/"
cp "$GC/org.jetbrains.kotlin/kotlin-script-runtime/2.0.20/4aea042b39014e0a924c2e1d4a21b6fff7e4d35/kotlin-script-runtime-2.0.20.jar" "$B/lib/"
cp "$GC/org.jetbrains.kotlinx/kotlinx-coroutines-core-jvm/1.9.0/9beade4c1c1569e4f36cbd2c37e02e3e41502601/kotlinx-coroutines-core-jvm-1.9.0.jar" "$B/lib/"
cp "$GC/org.jetbrains.intellij.deps/trove4j/1.0.20200330/3afb14d5f9ceb459d724e907a21145e8ff394f02/trove4j-1.0.20200330.jar" "$B/lib/"
cp "$GC/org.jetbrains/annotations/13.0/919f0dfe192fb4e063e7dacadee7f8bb9a2672a9/annotations-13.0.jar" "$B/lib/"
ls -l "$B/lib"

echo "== [2/9] aapt2 compile resources =="
"$AAPT2" compile --dir "$PROJ/app/src/main/res" -o "$B/res.zip"

echo "== [3/9] build manifest with package attribute =="
python - "$PROJ" "$B" <<'PY'
import sys, os
proj, b = sys.argv[1], sys.argv[2]
src = os.path.join(proj, 'app', 'src', 'main', 'AndroidManifest.xml')
dst = os.path.join(b, 'AndroidManifest.xml')
txt = open(src, encoding='utf-8').read()
if 'package=' not in txt.split('>', 1)[0]:
    txt = txt.replace('<manifest ', '<manifest package="com.iriscode.s9prores" ', 1)
open(dst, 'w', encoding='utf-8').write(txt)
print('manifest ->', dst)
PY

echo "== [4/9] aapt2 link =="
"$AAPT2" link -o "$B/out/app-unsigned.apk" -I "$ANDROID_JAR" --manifest "$B/AndroidManifest.xml" -R "$B/res.zip" --java "$B/gen" --min-sdk-version 21 --target-sdk-version 34 --version-code 2 --version-name 0.2.0 --auto-add-overlay

echo "== [5/9] javac R.java =="
set +e
"$JAVAC" -encoding UTF-8 -source 8 -target 8 -bootclasspath "$ANDROID_JAR" -d "$B/classes" $(find "$B/gen" -name '*.java') 2>&1 | grep -viE "bootstrap|obsolete|deprecat|warning"
set -e
find "$B/classes" -name '*.class' | wc -l

echo "== [6/9] kotlinc =="
"$JAVA" -cp "$B/lib/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect -classpath "$ANDROID_JAR;$B/lib/kotlin-stdlib-2.0.20.jar;$B/classes" -jvm-target 17 -d "$B/classes" $(find "$PROJ/app/src/main/java" -name '*.kt')
echo "total classes: $(find "$B/classes" -name '*.class' | wc -l)"

echo "== [7/9] d8 -> classes.dex =="
"$JAVA" -cp "$D8_JAR" com.android.tools.r8.D8 --lib "$ANDROID_JAR" --min-api 21 --debug --output "$B/dex" $(find "$B/classes" -name '*.class') "$B/lib/kotlin-stdlib-2.0.20.jar" "$B/lib/kotlinx-coroutines-core-jvm-1.9.0.jar"
ls -l "$B/dex"

echo "== [8/9] inject dex + zipalign =="
python - "$B" <<'PY'
import sys, zipfile, os
b = sys.argv[1]
src = os.path.join(b, 'out', 'app-unsigned.apk')
dst = os.path.join(b, 'out', 'app-withdex.apk')
with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as zout:
    for item in zin.infolist():
        zout.writestr(item, zin.read(item.filename))
    zout.write(os.path.join(b, 'dex', 'classes.dex'), 'classes.dex')
print('wrote', dst, os.path.getsize(dst))
PY
"$ZIPALIGN" -f -p 4 "$B/out/app-withdex.apk" "$B/out/app-aligned.apk"

echo "== [9/9] sign =="
KS="$PROJ/keystore/debug.keystore"
mkdir -p "$PROJ/keystore"
if [ -f "$B/debug.keystore" ] && [ ! -f "$KS" ]; then
  cp "$B/debug.keystore" "$KS"
fi
if [ ! -f "$KS" ]; then
  "$KEYTOOL" -genkeypair -keystore "$KS" -storepass android -keypass android -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1
fi
"$JAVA" -jar "$SIGN_JAR" sign --ks "$KS" --ks-pass pass:android --key-pass pass:android --v1-signing-enabled true --v2-signing-enabled true --out "$B/out/app-debug.apk" "$B/out/app-aligned.apk"
"$JAVA" -jar "$SIGN_JAR" verify --print-certs "$B/out/app-debug.apk" | head -8
ls -l "$B/out/app-debug.apk"
echo "BUILD OK"
