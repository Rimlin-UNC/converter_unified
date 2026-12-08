# Tesseract4Android exposes JNI-backed methods through this Java wrapper.
-keep class com.googlecode.tesseract.android.** { *; }

# PDFBox-Android instantiates SecurityHandler implementations reflectively.
-keep,allowobfuscation class * extends com.tom_roush.pdfbox.pdmodel.encryption.SecurityHandler {
    public <init>(...);
}

# Retain PDFBox document-interchange types that are resolved reflectively.
-keep,allowobfuscation class com.tom_roush.pdfbox.pdmodel.documentinterchange.** { *; }
