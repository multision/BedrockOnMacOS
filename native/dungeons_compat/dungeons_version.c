/*
 * Minecraft Dungeons compatibility DLL, loaded as version.dll from Blockintosh's launch folder for the game
 * (scripts/launcher_dungeons.py). It forwards every version.dll function to Wine's own, unchanged.
 *
 * Inside the game only (Dungeons-Win64-Shipping.exe, Steam's; Dungeons.exe in Binaries\Win64, the Xbox PC build's),
 * it also applies CodeWeavers' CrossOver fix for the game's endless
 * Microsoft sign-in (skip_keychain_listing), in memory: nothing on disk changes, the runtime stays as it was signed,
 * and every other program, including Steam, sees Credential Manager as usual.
 *
 * Copyright 2026 Blockintosh contributors. AGPL-3.0-only, as the rest of Blockintosh's own code.
 */
#include <windows.h>

static HMODULE real_version;

static FARPROC real( const char *name )
{
    if (!real_version) real_version = LoadLibraryW( L"C:\\windows\\system32\\version.dll" );
    return real_version ? GetProcAddress( real_version, name ) : NULL;
}

/* version.dll's functions take at most eight integer or pointer arguments, which the x64 calling convention passes
 * the same way whatever their types, so one pass-through shape forwards them all. */
typedef ULONG_PTR (WINAPI *pass_through)( ULONG_PTR, ULONG_PTR, ULONG_PTR, ULONG_PTR,
                                          ULONG_PTR, ULONG_PTR, ULONG_PTR, ULONG_PTR );

#define FORWARD(name) \
    ULONG_PTR WINAPI proxy_##name( ULONG_PTR a, ULONG_PTR b, ULONG_PTR c, ULONG_PTR d, \
                                   ULONG_PTR e, ULONG_PTR f, ULONG_PTR g, ULONG_PTR h ) \
    { \
        static pass_through target; \
        if (!target) target = (pass_through)(void (*)(void))real( #name ); \
        if (!target) { SetLastError( ERROR_PROC_NOT_FOUND ); return 0; } \
        return target( a, b, c, d, e, f, g, h ); \
    }

FORWARD(GetFileVersionInfoA)
FORWARD(GetFileVersionInfoW)
FORWARD(GetFileVersionInfoExA)
FORWARD(GetFileVersionInfoExW)
FORWARD(GetFileVersionInfoSizeA)
FORWARD(GetFileVersionInfoSizeW)
FORWARD(GetFileVersionInfoSizeExA)
FORWARD(GetFileVersionInfoSizeExW)
FORWARD(VerFindFileA)
FORWARD(VerFindFileW)
FORWARD(VerInstallFileA)
FORWARD(VerInstallFileW)
FORWARD(VerLanguageNameA)
FORWARD(VerLanguageNameW)
FORWARD(VerQueryValueA)
FORWARD(VerQueryValueW)

/* CredEnumerateW lists Wine's registry-backed credentials and then asks a second source: the macOS Keychain listing,
 * which may answer ERROR_NOT_SUPPORTED. What that listing adds sends the game's Microsoft sign-in back to the start
 * forever. CodeWeavers' fix for CrossOver makes that one function return 0 (nothing more) by patching advapi32.dll
 * on disk; here it is written in this process's memory only. The function is internal, so it is found by its opening
 * instructions, which differ with the compiler that built each Blockintosh Wine: Rosetta's (the pattern the CrossOver
 * fix uses), Intel's, and FEX's, whose advapi32 holds ARM64EC code for x86-64 programs beside plain ARM64 code no such
 * program runs. tests/test_dungeons_compat.py checks that each pinned Wine contains its pattern once; a new Wine that
 * doesn't needs its own here, or the endless sign-in is back. The game still finds the credentials it saved itself, so
 * it stays signed in. */
static const unsigned char rosetta_listing[] = {
    0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x55, 0x57, 0x56, 0x53, 0x48, 0x81, 0xec, 0x98, 0x00, 0x00, 0x00,
    0x0f, 0x29, 0x74, 0x24, 0x60, 0x0f, 0x29, 0x7c, 0x24, 0x70, 0x44, 0x0f, 0x29, 0x84, 0x24, 0x80, 0x00, 0x00, 0x00 };
static const unsigned char intel_listing[] = {
    0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x56, 0x57, 0x55, 0x53, 0x48, 0x81, 0xec, 0x98, 0x00, 0x00, 0x00,
    0x0f, 0x29, 0xb4, 0x24, 0x80, 0x00, 0x00, 0x00, 0x4d, 0x89, 0xcd, 0x4c, 0x89, 0xc7, 0x48, 0x89, 0x54, 0x24, 0x78,
    0x48, 0x85, 0xc9 };
static const unsigned char fex_listing[] = {
    0xff, 0x43, 0x02, 0xd1, 0xf3, 0x53, 0x05, 0xa9, 0xf5, 0x5b, 0x06, 0xa9, 0xf9, 0x6b, 0x07, 0xa9, 0xfb, 0x7b, 0x08, 0xa9,
    0xf6, 0x03, 0x04, 0xaa, 0xf9, 0x03, 0x03, 0xaa, 0xe1, 0x8b, 0x01, 0xa9 };

static const unsigned char x64_return_zero[] = { 0x31, 0xc0, 0xc3 };                                  /* xor eax, eax; ret */
static const unsigned char arm64_return_zero[] = { 0x00, 0x00, 0x80, 0x52, 0xc0, 0x03, 0x5f, 0xd6 };  /* mov w0, #0; ret */

static const struct { const unsigned char *code; DWORD size; const unsigned char *patch; DWORD patch_size; } listings[] = {
    { rosetta_listing, sizeof(rosetta_listing), x64_return_zero, sizeof(x64_return_zero) },
    { intel_listing, sizeof(intel_listing), x64_return_zero, sizeof(x64_return_zero) },
    { fex_listing, sizeof(fex_listing), arm64_return_zero, sizeof(arm64_return_zero) },
};

static unsigned char *find_code( HMODULE module, const unsigned char *code, DWORD length )
{
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *)module;
    IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS *)((BYTE *)module + dos->e_lfanew);
    IMAGE_SECTION_HEADER *section = IMAGE_FIRST_SECTION( nt );
    WORD i;

    for (i = 0; i < nt->FileHeader.NumberOfSections; ++i, ++section)
    {
        unsigned char *start = (BYTE *)module + section->VirtualAddress, *at;
        DWORD size = section->Misc.VirtualSize;
        if (!(section->Characteristics & IMAGE_SCN_MEM_EXECUTE) || size < length) continue;
        for (at = start; at + length <= start + size; ++at)
            if (!memcmp( at, code, length )) return at;
    }
    return NULL;
}

static void skip_keychain_listing( HMODULE advapi )
{
    unsigned char *found = NULL;
    DWORD protection, size;
    unsigned int i;

    for (i = 0; i < sizeof(listings) / sizeof(listings[0]); ++i)
        if ((found = find_code( advapi, listings[i].code, listings[i].size ))) break;
    if (!found)
    {
        OutputDebugStringA( "Blockintosh Dungeons: Keychain credential listing not found in advapi32; left as it is\n" );
        return;
    }
    size = listings[i].patch_size;
    /* Not executable while it is written: Apple silicon refuses pages that are both. */
    if (!VirtualProtect( found, size, PAGE_READWRITE, &protection ))
    {
        OutputDebugStringA( "Blockintosh Dungeons: Keychain credential listing can't be changed; left as it is\n" );
        return;
    }
    memcpy( found, listings[i].patch, size );
    VirtualProtect( found, size, protection, &protection );
    FlushInstructionCache( GetCurrentProcess(), found, size );
    OutputDebugStringA( "Blockintosh Dungeons: Keychain credential listing skipped in the game\n" );
}

static BOOL is_dungeons( void )
{
    WCHAR path[MAX_PATH];
    const WCHAR *name;
    DWORD length = GetModuleFileNameW( NULL, path, MAX_PATH );
    if (!length || length >= MAX_PATH) return FALSE;
    name = wcsrchr( path, L'\\' );
    name = name ? name + 1 : path;
    /* Steam's top-level Dungeons.exe is only a bootstrap Blockintosh never runs; the Xbox PC build's game is
     * Dungeons\Binaries\Win64\Dungeons.exe */
    return !lstrcmpiW( name, L"Dungeons-Win64-Shipping.exe" ) || !lstrcmpiW( name, L"Dungeons.exe" );
}

BOOL WINAPI DllMain( HINSTANCE instance, DWORD reason, void *reserved )
{
    if (reason == DLL_PROCESS_ATTACH)
    {
        DisableThreadLibraryCalls( instance );
        if (is_dungeons())
        {
            HMODULE advapi = LoadLibraryW( L"advapi32.dll" );
            if (advapi) skip_keychain_listing( advapi );
        }
    }
    return TRUE;
}
