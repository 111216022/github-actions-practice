// C++17 CLI：執行同目錄的 hello.py，保留輸出、逾時與嚴格比對結果。
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <io.h>
#include <fcntl.h>
#include <shellapi.h>
#ifdef _MSC_VER
#pragma comment(lib, "shell32.lib")
#endif
#else
#include <cerrno>
#include <csignal>
#include <sys/wait.h>
#include <unistd.h>
#endif

#include "testcase_crypto.hpp"

namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;

// 驗證 UTF-8，拒絕過長編碼、代理碼與超出 Unicode 範圍的碼點。
bool valid_utf8(const std::string& s) {
    for (size_t i = 0; i < s.size();) {
        unsigned char c = s[i++];
        if (c < 128) continue;
        unsigned count, value, minimum;
        if (c >= 0xc2 && c <= 0xdf) { count = 1; value = c & 31; minimum = 128; }
        else if (c >= 0xe0 && c <= 0xef) { count = 2; value = c & 15; minimum = 2048; }
        else if (c >= 0xf0 && c <= 0xf4) { count = 3; value = c & 7; minimum = 65536; }
        else return false;
        if (s.size() - i < count) return false;
        while (count--) {
            unsigned char next = s[i++];
            if ((next & 0xc0) != 0x80) return false;
            value = (value << 6) | (next & 63);
        }
        if (value < minimum || value > 0x10ffff || (value >= 0xd800 && value <= 0xdfff)) return false;
    }
    return true;
}

std::string normalize_output(const std::string& text) {
    std::string result;
    for (size_t i = 0; i < text.size(); ++i) {
        if (text[i] == '\r') {
            result += '\n';
            if (i + 1 < text.size() && text[i + 1] == '\n') ++i;
        } else result += text[i];
    }
    if (!result.empty() && result.back() == '\n') result.pop_back();
    return result;
}

fs::path expand_home(const std::string& value) {
    if (value == "~" || value.rfind("~/", 0) == 0 || value.rfind("~\\", 0) == 0) {
#ifdef _WIN32
        const char* home = std::getenv("USERPROFILE");
#else
        const char* home = std::getenv("HOME");
#endif
        if (home) return fs::u8path(home) / fs::u8path(value.size() > 2 ? value.substr(2) : "");
    }
    return fs::u8path(value);
}

std::string read_test_file(const fs::path& path) {
    std::ifstream file(path, std::ios::binary);
    if (!file) throw std::runtime_error("無法讀取檔案：" + path.u8string());
    std::string text((std::istreambuf_iterator<char>(file)), {});
    if (file.bad()) throw std::runtime_error("無法讀取檔案：" + path.u8string());
    if (text.compare(0, 3, "\xef\xbb\xbf") == 0) text.erase(0, 3);
    if (!valid_utf8(text)) throw std::runtime_error("無法讀取檔案（測資須為 UTF-8）");
    return text;
}

// 使用匿名暫存檔重導標準串流，避免大量輸入或輸出塞滿管線而死鎖。
struct TempFile {
    FILE* file = nullptr;
    TempFile() {
#ifdef _WIN32
        wchar_t directory[MAX_PATH + 1], name[MAX_PATH + 1];
        DWORD length = GetTempPathW(MAX_PATH + 1, directory);
        if (!length || length > MAX_PATH || !GetTempFileNameW(directory, L"val", 0, name))
            throw std::runtime_error("無法建立暫存檔");
        HANDLE handle = CreateFileW(name, GENERIC_READ | GENERIC_WRITE,
                                    FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                    nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_TEMPORARY | FILE_FLAG_DELETE_ON_CLOSE, nullptr);
        if (handle == INVALID_HANDLE_VALUE) {
            DeleteFileW(name);
            throw std::runtime_error("無法開啟暫存檔");
        }
        int fd = _open_osfhandle(reinterpret_cast<intptr_t>(handle), _O_RDWR | _O_BINARY);
        if (fd < 0) CloseHandle(handle);
        else {
            file = _fdopen(fd, "w+b");
            if (!file) _close(fd);
        }
#else
        file = std::tmpfile();
#endif
        if (!file) throw std::runtime_error("無法建立暫存檔");
    }
    ~TempFile() { std::fclose(file); }
    TempFile(const TempFile&) = delete;
    TempFile& operator=(const TempFile&) = delete;
    std::string read() {
        std::rewind(file);
        std::string text;
        char buffer[8192];
        size_t n;
        while ((n = std::fread(buffer, 1, sizeof buffer, file))) text.append(buffer, n);
        if (std::ferror(file)) throw std::runtime_error("無法讀取暫存輸出");
        return text;
    }
};

struct Result {
    std::string out, err;
    long long code = -1;
    bool timeout = false;
    double elapsed = 0;
};

#ifdef _WIN32
// 遵循 Windows 命令列的引號與反斜線規則，不經過 shell。
std::wstring quote(const std::wstring& text) {
    std::wstring result = L"\"";
    size_t slashes = 0;
    for (wchar_t c : text) {
        if (c == L'\\') { ++slashes; continue; }
        result.append(c == L'"' ? slashes * 2 + 1 : slashes, L'\\');
        result += c;
        slashes = 0;
    }
    result.append(slashes * 2, L'\\');
    return result + L'"';
}
#endif

Result run(const fs::path& script, const std::string& python, const std::string& input, double timeout, const std::string& source_hash = "") {
    // Read once, verify, then compile those same bytes. Do not reopen after checking.
    const std::string launcher =
        "import sys, hashlib; "
        "p, expected = sys.argv[1:]; "
        "source = open(p, 'rb').read(); "
        "actual = hashlib.sha256(source).hexdigest(); "
        "sys.argv = [p]; "
        "exec(\"if actual != expected: raise RuntimeError('Source changed during validation')\"); "
        "exec(compile(source, p, 'exec'), "
        "{'__name__': '__main__', '__file__': p, '__package__': None, '__spec__': None, '__cached__': None})";
    TempFile in, out, err;
    if (std::fwrite(input.data(), 1, input.size(), in.file) != input.size())
        throw std::runtime_error("無法寫入測資暫存檔");
    std::rewind(in.file);
    Result result;
    auto start = Clock::now();
#ifdef _WIN32
    STARTUPINFOW startup{};
    startup.cb = sizeof startup;
    startup.dwFlags = STARTF_USESTDHANDLES;
    HANDLE handles[3]{};
    FILE* files[] = {in.file, out.file, err.file};
    for (int i = 0; i < 3; ++i) {
        if (!DuplicateHandle(GetCurrentProcess(), reinterpret_cast<HANDLE>(_get_osfhandle(_fileno(files[i]))),
                             GetCurrentProcess(), &handles[i], 0, TRUE, DUPLICATE_SAME_ACCESS)) {
            for (HANDLE h : handles) if (h) CloseHandle(h);
            throw std::runtime_error("無法建立子程序串流");
        }
    }
    startup.hStdInput = handles[0]; startup.hStdOutput = handles[1]; startup.hStdError = handles[2];
    PROCESS_INFORMATION process{};
    std::wstring command = quote(fs::u8path(python).wstring()) + L" -X utf8 " + quote(script.wstring());
    if (!source_hash.empty())
        command = quote(fs::u8path(python).wstring()) + L" -X utf8 -c " +
                  quote(fs::u8path(launcher).wstring()) + L" " + quote(script.wstring()) +
                  L" " + quote(fs::u8path(source_hash).wstring());
    BOOL created = CreateProcessW(nullptr, command.data(), nullptr, nullptr, TRUE, CREATE_NO_WINDOW,
                                  nullptr, script.parent_path().c_str(), &startup, &process);
    DWORD launch_error = created ? 0 : GetLastError();
    for (HANDLE h : handles) CloseHandle(h);
    if (!created) throw std::runtime_error("無法啟動執行檔，Windows 錯誤：" + std::to_string(launch_error));
    CloseHandle(process.hThread);
    while (WaitForSingleObject(process.hProcess, 10) == WAIT_TIMEOUT) {
        if (std::chrono::duration<double>(Clock::now() - start).count() >= timeout) {
            result.timeout = true;
            TerminateProcess(process.hProcess, 1);
            WaitForSingleObject(process.hProcess, INFINITE);
            break;
        }
    }
    DWORD code;
    if (GetExitCodeProcess(process.hProcess, &code) && !result.timeout) result.code = code;
    CloseHandle(process.hProcess);
#else
    pid_t pid = fork();
    if (pid < 0) throw std::runtime_error("無法啟動執行檔：fork 失敗");
    if (pid == 0) {
        if (dup2(fileno(in.file), STDIN_FILENO) < 0 || dup2(fileno(out.file), STDOUT_FILENO) < 0 ||
            dup2(fileno(err.file), STDERR_FILENO) < 0 || chdir(script.parent_path().c_str()) != 0) _exit(126);
        if (!source_hash.empty())
            execlp(python.c_str(), python.c_str(), "-X", "utf8", "-c", launcher.c_str(),
                   script.c_str(), source_hash.c_str(), static_cast<char*>(nullptr));
        else
            execlp(python.c_str(), python.c_str(), "-X", "utf8", script.c_str(), static_cast<char*>(nullptr));
        perror("無法啟動執行檔");
        _exit(127);
    }
    const auto evaluation_start = Clock::now();
    int status = 0;
    for (;;) {
        pid_t waited = waitpid(pid, &status, WNOHANG);
        if (waited == pid) break;
        if (waited < 0 && errno != EINTR) throw std::runtime_error("無法等待子程序");
        if (std::chrono::duration<double>(Clock::now() - start).count() >= timeout) {
            result.timeout = true;
            kill(pid, SIGKILL);
            while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
            break;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    if (!result.timeout) result.code = WIFEXITED(status) ? WEXITSTATUS(status) : -WTERMSIG(status);
#endif
    result.elapsed = std::chrono::duration<double>(Clock::now() - start).count();
    result.out = out.read(); result.err = err.read();
    return result;
}

void print_output(const std::string& title, const std::string& text) {
    std::cout << "--- " << title << " ---\n";
    if (text.empty()) { std::cout << "（空）\n"; return; }
    // 無效位元組以替代字元顯示；比對前仍對原始輸出做嚴格 UTF-8 驗證。
    for (size_t i = 0; i < text.size();) {
        size_t n = 1;
        unsigned char c = text[i];
        if (c >= 0xc2 && c <= 0xdf) n = 2;
        else if (c >= 0xe0 && c <= 0xef) n = 3;
        else if (c >= 0xf0 && c <= 0xf4) n = 4;
        std::string piece = text.substr(i, n);
        if (valid_utf8(piece)) { std::cout << piece; i += n; }
        else { std::cout << "\xef\xbf\xbd"; ++i; }
    }
    if (text.back() != '\n') std::cout << '\n';
}

fs::path executable_path(const char* argv0) {
#ifdef _WIN32
    (void)argv0;
    std::vector<wchar_t> buffer(32768);
    DWORD n = GetModuleFileNameW(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
    if (!n || n == buffer.size()) throw std::runtime_error("無法取得執行檔路徑");
    return fs::path(std::wstring(buffer.data(), n));
#else
    std::error_code error;
    auto path = fs::read_symlink("/proc/self/exe", error);
    if (!error) return path;
    return fs::canonical(argv0);
#endif
}

// Obfuscation only: both XOR shares ship in the executable and can be recovered.
// Volatile reads prevent optimized builds from folding the decoded key into a literal.
static const volatile unsigned char EMBEDDED_AES_KEY_DATA[] = {
    0x6d, 0xc7, 0x8f, 0x73, 0x5b, 0x0e, 0x42, 0x27, 0x13, 0x9d, 0xa8, 0x9e, 0x20, 0xc6, 0x9a, 0x04,
    0x07, 0x18, 0xd9, 0x6f, 0xc6, 0x32, 0x81, 0x9a, 0x1c, 0x5b, 0x60, 0x64, 0x65, 0xb5, 0x84, 0x8d,
    0x48, 0x71, 0x00, 0x40, 0x73, 0x40, 0xdd, 0xdd, 0x4c, 0x82, 0xaa, 0x92, 0xbb, 0xa0, 0x6f, 0x26,
    0xde, 0xec, 0x7e, 0xaf, 0x64, 0xce, 0x53, 0x64, 0x00, 0x4e, 0x43, 0xf6, 0x5b, 0x71, 0x24, 0x0e,
};
static const volatile unsigned char EMBEDDED_AES_KEY_MASK[] = {
    0x5b, 0xf2, 0xb8, 0x11, 0x6b, 0x68, 0x27, 0x1f, 0x22, 0xac, 0x9c, 0xae, 0x10, 0xf0, 0xa9, 0x35,
    0x37, 0x7d, 0xbf, 0x5c, 0xa7, 0x0b, 0xb8, 0xf9, 0x2a, 0x3d, 0x05, 0x56, 0x06, 0x81, 0xb1, 0xe8,
    0x7b, 0x10, 0x61, 0x21, 0x45, 0x70, 0xeb, 0xea, 0x2a, 0xb1, 0x98, 0xab, 0x8e, 0xc6, 0x0e, 0x43,
    0xba, 0x8d, 0x4d, 0x9a, 0x52, 0xfd, 0x6a, 0x57, 0x33, 0x2a, 0x20, 0xce, 0x69, 0x17, 0x16, 0x36,
};

static const volatile unsigned char EMBEDDED_PRIVATE_KEY_DATA[] = {
    0x91, 0x15, 0x43, 0x16, 0x17, 0x6e, 0xa3, 0x16, 0x79, 0x02, 0xe7, 0xf4, 0xaf, 0x7d, 0x12, 0x58,
    0x77, 0xb6, 0xff, 0xfe, 0x5b, 0xf0, 0xd8, 0x99, 0xb2, 0x1f, 0xef, 0x0d, 0x66, 0x4d, 0xcf, 0x50,
    0xdb, 0x99, 0xce, 0x6c, 0xe9, 0x25, 0xdf, 0x29, 0x45, 0x2e, 0xac, 0x59, 0xcf, 0x9e, 0xbc, 0xa9,
    0xd8, 0x73, 0x6f, 0x86, 0xcd, 0x18, 0x3b, 0xe7, 0xb5, 0x32, 0x5a, 0xa3, 0x86, 0x09, 0xd3, 0x7d,
    0xc8, 0x8e, 0x03, 0xdc, 0xd4, 0x8a, 0x08, 0xe0, 0x98, 0xaa, 0xbe, 0x2a, 0xae, 0xec, 0xb5, 0xa2,
    0xeb, 0x84, 0xc6, 0x6d, 0x54, 0x68, 0xca, 0xa2, 0x56, 0x5f, 0x1d, 0x45, 0x41, 0x0b, 0xfe, 0xdf,
    0x97, 0x52, 0xcf, 0x94, 0x0b, 0xe2, 0xc5, 0x60, 0xc3, 0x68, 0x5c, 0x3b, 0x10, 0x86, 0x02, 0x84,
    0xd4, 0x23, 0xb8, 0xcc, 0xde, 0x2b, 0x2f, 0x90, 0x6d, 0x08, 0x88, 0xe6, 0xe1, 0x29, 0xe7, 0xc7,
    0x14, 0x41, 0xee, 0x18, 0x5d, 0x8b, 0x50, 0x1a, 0xee, 0x4f, 0x0c, 0x00, 0x6f, 0xc6, 0x66, 0x0e,
    0xb3, 0xdb, 0xbe, 0x39, 0x9f, 0x73, 0x54, 0x2c, 0x2a, 0x57, 0x24, 0x6a, 0xd7, 0x4c, 0x3a, 0xeb,
    0xce, 0x9a, 0x23, 0x26, 0x52, 0x8d, 0x71, 0x19, 0x69, 0xe4, 0x29, 0x0b, 0x54, 0x89, 0x50, 0x83,
    0x2d, 0x58, 0xe0, 0xb0, 0xc0, 0x4f, 0x7c, 0x7e, 0x0e, 0x6b, 0xca, 0x30, 0xaa, 0x42, 0xc5, 0x69,
    0xf9, 0x59, 0x4a, 0xe0, 0xe8, 0x4b, 0x15, 0x21, 0xf6, 0x7d, 0xce, 0x5d, 0xbb, 0x4e, 0x49, 0xa7,
    0x06, 0xc7, 0x7c, 0x8f, 0xd5, 0x27, 0x18, 0xdd, 0x21, 0xd1, 0x5e, 0x2c, 0xeb, 0xcb, 0x5e, 0xbc,
    0xd5, 0xf9, 0xdb, 0x6f, 0xa2, 0xaf, 0xb4, 0x85, 0x09, 0xf3, 0x80, 0xcd, 0xae, 0xfd, 0x44, 0x8f,
    0x1f,
};
static const volatile unsigned char EMBEDDED_PRIVATE_KEY_MASK[] = {
    0xbc, 0x38, 0x6e, 0x3b, 0x3a, 0x2c, 0xe6, 0x51, 0x30, 0x4c, 0xc7, 0xa4, 0xfd, 0x34, 0x44, 0x19,
    0x23, 0xf3, 0xdf, 0xb5, 0x1e, 0xa9, 0xf5, 0xb4, 0x9f, 0x32, 0xc2, 0x07, 0x2b, 0x04, 0x88, 0x18,
    0x9a, 0xfe, 0x8b, 0x2d, 0xa4, 0x67, 0x92, 0x6e, 0x07, 0x57, 0xdd, 0x1e, 0x9c, 0xd3, 0x88, 0x90,
    0x99, 0x14, 0x2a, 0xc1, 0x8e, 0x5b, 0x4a, 0xa0, 0xe6, 0x7f, 0x6e, 0x9a, 0xc7, 0x7e, 0x96, 0x35,
    0x8a, 0xc9, 0x33, 0xab, 0xb5, 0xfd, 0x41, 0xa2, 0xd9, 0xfb, 0xef, 0x4d, 0x9d, 0x84, 0xc7, 0xc4,
    0xad, 0xeb, 0xa0, 0x08, 0x0c, 0x59, 0xa7, 0xe4, 0x1e, 0x0a, 0x4e, 0x1f, 0x4b, 0x66, 0x86, 0xe7,
    0xd4, 0x79, 0xfc, 0xcc, 0x3c, 0xa6, 0xb1, 0x29, 0x93, 0x06, 0x3b, 0x70, 0x74, 0xc1, 0x3b, 0xec,
    0xb2, 0x57, 0xf6, 0xb9, 0x94, 0x4d, 0x5e, 0xf5, 0x05, 0x5a, 0xc9, 0xa8, 0xa2, 0x68, 0xa6, 0x94,
    0x6d, 0x76, 0x80, 0x57, 0x38, 0xbc, 0x02, 0x51, 0xbf, 0x0a, 0x3a, 0x76, 0x2b, 0x91, 0x3c, 0x6b,
    0x82, 0xb2, 0xdd, 0x52, 0xab, 0x31, 0x6c, 0x67, 0x53, 0x2d, 0x40, 0x18, 0xa2, 0x46, 0x5b, 0xaf,
    0xa2, 0xed, 0x4c, 0x0d, 0x7d, 0xbc, 0x08, 0x78, 0x33, 0x87, 0x7f, 0x33, 0x04, 0xeb, 0x16, 0xd5,
    0x55, 0x6a, 0x8a, 0xfa, 0xa5, 0x19, 0x06, 0x1c, 0x36, 0x40, 0xb3, 0x47, 0xcd, 0x72, 0x9d, 0x2e,
    0x9f, 0x3c, 0x01, 0xa7, 0xdb, 0x64, 0x4d, 0x5b, 0xc7, 0x09, 0xf9, 0x3e, 0xcc, 0x39, 0x30, 0x92,
    0x5c, 0xf3, 0x15, 0xba, 0xe7, 0x6f, 0x12, 0xf0, 0x0c, 0xfc, 0x73, 0x01, 0xae, 0x85, 0x1a, 0x9c,
    0x85, 0xab, 0x92, 0x39, 0xe3, 0xfb, 0xf1, 0xa5, 0x42, 0xb6, 0xd9, 0xe0, 0x83, 0xd0, 0x69, 0xa2,
    0x15,
};

template <size_t N>
std::string decode_embedded_key(const volatile unsigned char (&data)[N],
                                const volatile unsigned char (&mask)[N]) {
    std::string decoded(N, '\0');
    for (size_t i = 0; i < N; ++i) decoded[i] = static_cast<char>(data[i] ^ mask[i]);
    return decoded;
}

// Wipe the caller's temporary on normal completion and exception paths.
struct KeyCleanup {
    std::string& value;
    ~KeyCleanup() { OPENSSL_cleanse(value.data(), value.size()); }
    explicit KeyCleanup(std::string& text) : value(text) {}
    KeyCleanup(const KeyCleanup&) = delete;
    KeyCleanup& operator=(const KeyCleanup&) = delete;
};

int main(int argc, char** argv) {
#ifdef _WIN32
    SetConsoleOutputCP(CP_UTF8);
    // Windows 的窄字元 argv 可能無法表示中文路徑，從原始 Unicode 命令列轉為 UTF-8。
    int wide_count = 0;
    wchar_t** wide_args = CommandLineToArgvW(GetCommandLineW(), &wide_count);
    if (!wide_args) { std::cerr << "無法讀取命令列\n"; return 2; }
    std::vector<std::string> arguments;
    for (int i = 0; i < wide_count; ++i) {
        int n = WideCharToMultiByte(CP_UTF8, 0, wide_args[i], -1, nullptr, 0, nullptr, nullptr);
        std::string value(n, '\0');
        WideCharToMultiByte(CP_UTF8, 0, wide_args[i], -1, value.data(), n, nullptr, nullptr);
        value.pop_back();
        arguments.push_back(value);
    }
    LocalFree(wide_args);
    std::vector<char*> argument_pointers;
    for (auto& argument : arguments) argument_pointers.push_back(argument.data());
    argc = wide_count;
    argv = argument_pointers.data();
#endif
    std::string input_path, expected_path, testcases_path, private_key_path, secret_key_path, certificate_path;
#ifdef _WIN32
    std::string python = "python";
#else
    std::string python = "python3";
#endif
    double timeout = 5;
    std::vector<TestCase> cases;
    fs::path script;
    std::string source_code, source_hash, tests_hash;
    size_t passed_count = 0;
    try {
        for (int i = 1; i < argc; ++i) {
            std::string option = argv[i];
            if (option == "--help" || option == "-h") {
                std::cout << "validator --input FILE --expected FILE [--timeout SECONDS] [--python EXECUTABLE]\n"
                             "validator --testcases FILE.enc [--secret-key KEY.hex] [--certificate FILE.json] [--private-key SIGNING.pem] [--timeout SECONDS] [--python EXECUTABLE]\n"
                             "Embedded AES key decrypts testcases by default; ECDSA private key signs certificates (embedded demo key by default).\n"
                             "執行同目錄的 hello.py；預設時間上限為 5 秒。\n";
                return 0;
            }
            auto equal = option.find('=');
            std::string value;
            if (equal != std::string::npos) { value = option.substr(equal + 1); option.resize(equal); }
            else if (i + 1 < argc) value = argv[++i];
            else throw std::runtime_error("缺少參數值：" + option);
            if (option == "--input") input_path = value;
            else if (option == "--expected") expected_path = value;
            else if (option == "--testcases") testcases_path = value;
            else if (option == "--secret-key") secret_key_path = value;
            else if (option == "--certificate") certificate_path = value;
            else if (option == "--private-key") private_key_path = value;
            else if (option == "--python") python = value;
            else if (option == "--timeout") {
                size_t used = 0;
                try { timeout = std::stod(value, &used); }
                catch (...) { throw std::runtime_error("時間上限必須是大於 0 的有限秒數"); }
                if (used != value.size() || !std::isfinite(timeout) || timeout <= 0)
                    throw std::runtime_error("時間上限必須是大於 0 的有限秒數");
            } else throw std::runtime_error("未知參數：" + option);
        }
        if (testcases_path.empty()) {
            if (input_path.empty() || expected_path.empty() || !secret_key_path.empty())
                throw std::runtime_error("必須指定 --input 與 --expected，或 --testcases");
        } else if (!input_path.empty() || !expected_path.empty()) {
            throw std::runtime_error("--testcases 不能混用 --input / --expected");
        }
        if (!private_key_path.empty() && certificate_path.empty())
            throw std::runtime_error("--private-key requires --certificate");
        if (!certificate_path.empty()) {
            auto target = fs::weakly_canonical(expand_home(certificate_path));
            for (const auto& source : {input_path, expected_path, testcases_path, secret_key_path, private_key_path})
                if (!source.empty() && target == fs::weakly_canonical(expand_home(source)))
                    throw std::runtime_error("Certificate must not overwrite input or key files");
            if (fs::exists(target)) throw std::runtime_error("Certificate output already exists");
        }
        // 含目錄的 Python 路徑須在切換子程序工作目錄前解析。
        if (fs::u8path(python).has_parent_path()) python = fs::absolute(fs::u8path(python)).u8string();
        script = executable_path(argv[0]).parent_path() / "hello.py";
        if (!fs::is_regular_file(script)) throw std::runtime_error("找不到要驗證的 hello.py：" + script.u8string());
        if (!certificate_path.empty()) {
            auto bytes = testcase_crypto::read_binary(script);
            source_code.assign(bytes.begin(), bytes.end());
            if (!valid_utf8(source_code)) throw std::runtime_error("Certificate source must be UTF-8");
            source_hash = testcase_crypto::sha256(source_code);
        }
        if (testcases_path.empty()) {
            cases.push_back({"", read_test_file(expand_home(input_path)), read_test_file(expand_home(expected_path))});
            const auto& item = cases.front();
            auto plain = testcase_crypto::canonical_json(nlohmann::json::array({
                {{"id", item.id}, {"input", item.input}, {"expected", item.expected}}}));
            tests_hash = testcase_crypto::sha256(plain);
        } else {
            auto encrypted = testcase_crypto::read_binary(expand_home(testcases_path));
            auto secret = secret_key_path.empty() ? decode_embedded_key(EMBEDDED_AES_KEY_DATA, EMBEDDED_AES_KEY_MASK) : read_test_file(expand_home(secret_key_path));
            KeyCleanup secret_cleanup(secret);
            auto plain = testcase_crypto::decrypt(encrypted, secret);
            cases = testcase_crypto::parse(plain);
            tests_hash = testcase_crypto::sha256(plain);
        }
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n'; return 2;
    }
    const auto evaluation_start = Clock::now();
    int status = 0;
    for (const auto& item : cases) {
        const auto& input = item.input;
        const auto& expected = item.expected;
        if (!item.id.empty()) std::cout << "Testcase: " << item.id << '\n';
        try {
            Result result = run(script, python, input, timeout, source_hash);
            auto actual = normalize_output(result.out), answer = normalize_output(expected);
            bool passed = !result.timeout && result.code == 0 && valid_utf8(result.out) && actual == answer;
            if (passed) ++passed_count;
            std::string message;
            if (result.timeout) message = "執行逾時，已停止執行程式。";
            else if (result.code != 0) message = "執行失敗：結束代碼 " + std::to_string(result.code);
            else if (!valid_utf8(result.out)) message = "無法比較：程式輸出不是有效的 UTF-8 文字。";
            else if (passed) message = "通過：實際輸出與預期輸出相符。";
            else {
                size_t i = 0, line = 1;
                while (i < actual.size() && i < answer.size() && actual[i] == answer[i]) {
                    if (actual[i++] == '\n') ++line;
                }
                // 一邊缺少行時，差異位於新增的下一行。
                if ((i == actual.size() && i < answer.size() && answer[i] == '\n') ||
                    (i == answer.size() && i < actual.size() && actual[i] == '\n')) ++line;
                message = "未通過：第 " + std::to_string(line) + " 行不同（包含空白差異）。";
            }
            std::cout << (passed ? "PASS：" : "FAIL：") << message << '\n'
                      << "耗時：" << std::fixed << std::setprecision(3) << result.elapsed << " 秒；程式結束代碼："
                      << (result.timeout ? "無" : std::to_string(result.code)) << '\n';
            print_output("實際輸出（stdout）", result.out);
            if (!passed) print_output("預期輸出", expected);
            if (!result.err.empty()) print_output("程式錯誤訊息（stderr）", result.err);
            if (!passed) status = 1;
        } catch (const std::exception& error) {
            std::cout << "FAIL：無法啟動或執行程式：" << error.what() << '\n'; status = 1;
        }
    }
    const auto runtime_ns = std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - evaluation_start).count();
    if (!certificate_path.empty() && status != 0) {
        std::cout << "Certificate skipped: not all testcases passed.\n";
    }
    if (!certificate_path.empty() && status == 0) {
        try {
            auto final_bytes = testcase_crypto::read_binary(script);
            if (std::string(final_bytes.begin(), final_bytes.end()) != source_code)
                throw std::runtime_error("Source changed during validation; certificate not created");
            std::string signing_key = private_key_path.empty() ? decode_embedded_key(EMBEDDED_PRIVATE_KEY_DATA, EMBEDDED_PRIVATE_KEY_MASK) :
                                      read_test_file(expand_home(private_key_path));
            KeyCleanup signing_cleanup(signing_key);
            nlohmann::json payload = {
                {"algorithm", "ECDSA-P256-SHA256"}, {"format", "validator-certificate-v4"},
                {"passed", passed_count}, {"runtime_ns", runtime_ns}, {"source_code", source_code},
                {"source_file", script.filename().u8string()}, {"tests_sha256", tests_hash}, {"total", cases.size()}};
            nlohmann::json envelope = {{"payload", payload}, {"signature", testcase_crypto::sign(testcase_crypto::canonical_json(payload), signing_key)}};
            std::ofstream output(expand_home(certificate_path), std::ios::binary);
            output << envelope.dump(2) << '\n';
            output.close();
            if (!output) throw std::runtime_error("Cannot write certificate");
            std::cout << "Certificate written: " << fs::absolute(expand_home(certificate_path)).u8string() << '\n';
        } catch (const std::exception& error) {
            std::cerr << "error: " << error.what() << '\n'; return 2;
        }
    }
    return status;
}
