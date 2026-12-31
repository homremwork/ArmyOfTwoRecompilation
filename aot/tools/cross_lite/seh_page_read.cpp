// Separate translation unit, no LTO. Read one byte in this test process.
// The caller passes either a readable control byte or its own private page.
extern "C" __declspec(noinline) void ao2_page_read(const void* ptr) {
  (void)*static_cast<const volatile unsigned char*>(ptr);
}
