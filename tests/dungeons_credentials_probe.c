/* Run as Dungeons-Win64-Shipping.exe beside dungeons_version.dll (as version.dll): is the Keychain listing skipped?
 * Its argument is host_enumerate_credentials' RVA in the engine's advapi32. Only once that function starts with the
 * patch are credentials saved, listed and deleted, so this never lists the player's Keychain. */
#include <windows.h>
#include <wincred.h>
#include <stdio.h>
#include <stdlib.h>

int main( int argc, char **argv )
{
    static const unsigned char x64[] = { 0x31, 0xc0, 0xc3 }, arm64[] = { 0x00, 0x00, 0x80, 0x52, 0xc0, 0x03, 0x5f, 0xd6 };
    static WCHAR target[] = L"BlockintoshProbe:sign-in", user[] = L"probe";
    static char blob[] = "synthetic";
    CREDENTIALW saved = { 0 }, **list = NULL;
    DWORD ignored, count = 0;
    unsigned char *code;
    int patched, listed, none;

    if (argc != 2) return 2;
    GetFileVersionInfoSizeW( L"C:\\windows\\system32\\kernel32.dll", &ignored );   /* imports version.dll, as the game does */
    code = (unsigned char *)GetModuleHandleW( L"advapi32.dll" ) + strtoul( argv[1], NULL, 0 );
    patched = !memcmp( code, x64, sizeof(x64) ) || !memcmp( code, arm64, sizeof(arm64) );
    printf( "patched %d\n", patched );
    if (!patched) return 1;
    none = !CredEnumerateW( L"BlockintoshProbe:*", 0, &count, &list ) && GetLastError() == ERROR_NOT_FOUND;
    saved.Type = CRED_TYPE_GENERIC; saved.TargetName = target; saved.UserName = user;
    saved.CredentialBlob = (BYTE *)blob; saved.CredentialBlobSize = sizeof(blob); saved.Persist = CRED_PERSIST_LOCAL_MACHINE;
    if (!CredWriteW( &saved, 0 )) { printf( "write failed %lu\n", GetLastError() ); return 1; }
    listed = CredEnumerateW( L"BlockintoshProbe:*", 0, &count, &list ) && count == 1 &&
             list[0]->CredentialBlobSize == sizeof(blob) && !memcmp( list[0]->CredentialBlob, blob, sizeof(blob) );
    CredDeleteW( target, CRED_TYPE_GENERIC, 0 );
    printf( "none %d listed %d\n", none, listed );
    return !(none && listed);
}
