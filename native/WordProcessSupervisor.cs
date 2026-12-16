using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace ConverterUnified
{
    // Parent-owned kill-on-close job. No process-name killing and no shell paths.
    internal static class WordProcessSupervisor
    {
        internal const string WorkerFlag = "--internal-word-worker";
        internal const int DefaultTimeoutMilliseconds = 180000;

        private static string Encode(string text) { return Convert.ToBase64String(Encoding.UTF8.GetBytes(text)); }
        private static string Decode(string text) { return Encoding.UTF8.GetString(Convert.FromBase64String(text)); }

        [DllImport("user32.dll", SetLastError = true)]
        private static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);

        private static void ClaimWord(object word)
        {
            uint pid;
            long hwnd = Convert.ToInt64(WordInterop.GetProp(word, "Hwnd"));
            if (GetWindowThreadProcessId(new IntPtr(hwnd), out pid) == 0 || pid == 0)
                throw new InvalidOperationException("Не определён владелец экземпляра Word.");
            Console.WriteLine("CLAIM " + pid.ToString(System.Globalization.CultureInfo.InvariantCulture));
            Console.Out.Flush();
            if (Console.ReadLine() != "OWNED")
                throw new InvalidOperationException("Владение экземпляром Word не подтверждено.");
        }

        // Runs before normal GUI/CLI initialization, only for the private pipe protocol.
        internal static int RunWorker()
        {
            Console.SetIn(new StreamReader(Console.OpenStandardInput(), Encoding.UTF8));
            Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true });
            try
            {
                PdfEngine.HardenDllSearchPath();
                if (!RuntimeProfile.EnsureVerified()) throw new InvalidOperationException("Ошибка целостности сборки.");
                string request = Console.ReadLine();
                if (request == null || request.Length > 1048576)
                    throw new InvalidDataException("Некорректный запрос процесса Word.");
                string[] fields = request.Split('\t');
                int retries;
                if (fields.Length != 4 || (fields[0] != "PDF" && fields[0] != "TEXT" && fields[0] != "PROBE" && fields[0] != "HANG") ||
                    !int.TryParse(fields[3], out retries) || retries < 1 || retries > 10)
                    throw new InvalidDataException("Некорректный протокол процесса Word.");
                string source = Decode(fields[1]);
                string destination = Decode(fields[2]);
                if (!Path.IsPathRooted(source) || !Path.IsPathRooted(destination) ||
                    string.Equals(source, destination, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Небезопасные пути задания Word.");
                if (fields[0] == "HANG") Thread.Sleep(Timeout.Infinite);
                if (fields[0] == "PROBE") File.WriteAllText(destination, "SUPERVISOR_OK", Encoding.UTF8);
                else if (fields[0] == "PDF")
                {
                    if (AppConstants.IsExcel(source)) ExcelInterop.Export(source, destination, ClaimWord);
                    else using (WordComSession session = new WordComSession(AppConstants.WordSessionRecycleEvery, ClaimWord))
                        session.ConvertToPdf(source, destination, retries, null);
                }
                else
                {
                    string text = WordInterop.ExtractPlainTextInProcess(source, ClaimWord);
                    if (text == null) throw new InvalidOperationException("Word не извлёк текст.");
                    File.WriteAllText(destination, text, new UTF8Encoding(false));
                }
                Console.WriteLine("OK");
                return 0;
            }
            catch (Exception ex)
            {
                Console.WriteLine("ERROR " + Encode(WordInterop.UnwrapTargetInvocation(ex).Message));
                return 1;
            }
        }

        internal static void ConvertToPdf(string source, string destination, int retries,
            Func<bool> cancelled, int timeoutMilliseconds)
        {
            Run("PDF", source, destination, retries, cancelled, timeoutMilliseconds);
        }

        internal static string ExtractPlainText(string source, Func<bool> cancelled)
        {
            string destination = TempWorkspace.CreateFile("cu_word_text_", ".txt");
            try
            {
                Run("TEXT", source, destination, 1, cancelled, DefaultTimeoutMilliseconds);
                return File.ReadAllText(destination, Encoding.UTF8);
            }
            finally { AtomicFile.TryDelete(destination); }
        }

        // Deterministic runtime test of the packaged executable without installing Word.
        internal static int SelfTest()
        {
            string source = TempWorkspace.CreateFile("cu_probe_", ".txt");
            string destination = TempWorkspace.CreateFile("cu_probe_out_", ".txt");
            string cacheDirectory = TempWorkspace.CreateDir("cu_cache_probe_");
            try
            {
                File.WriteAllText(source, "source");
                Run("PROBE", source, destination, 1, null, 15000);
                if (File.ReadAllText(destination) != "SUPERVISOR_OK") throw new InvalidDataException("Worker result mismatch.");
                bool timedOut = false;
                try { Run("HANG", source, destination, 1, null, 1000); }
                catch (TimeoutException) { timedOut = true; }
                if (!timedOut) throw new InvalidOperationException("Worker timeout failed.");
                Stopwatch cancellation = Stopwatch.StartNew();
                bool cancelled = false;
                try { Run("HANG", source, destination, 1, delegate { return cancellation.ElapsedMilliseconds > 750; }, 15000); }
                catch (OperationCanceledException) { cancelled = true; }
                if (!cancelled || File.ReadAllText(source) != "source" || File.ReadAllText(destination) != "SUPERVISOR_OK")
                    throw new InvalidOperationException("Cancellation or source preservation failed.");
                ConversionCache cache = new ConversionCache(cacheDirectory);
                cache.Put("source", "params", destination, new FileInfo(destination).Length);
                string hit;
                if (!cache.TryGetHit("source", "params", out hit)) throw new InvalidOperationException("Cache fingerprint hit failed.");
                long previousSize = new FileInfo(destination).Length;
                byte[] edited = File.ReadAllBytes(destination);
                edited[edited.Length - 1] ^= 1;
                File.WriteAllBytes(destination, edited);
                if (new FileInfo(destination).Length != previousSize || cache.TryGetHit("source", "params", out hit))
                    throw new InvalidOperationException("Cache accepted a same-size edited result.");
                BatchPreflight.SelfTest(cacheDirectory);
                Console.WriteLine("SUPERVISOR_OK: process / job / timeout / cancellation / source preservation / cache fingerprint");
                return 0;
            }
            catch (Exception ex) { Console.Error.WriteLine(ex.ToString()); return 1; }
            finally { AtomicFile.TryDelete(source); AtomicFile.TryDelete(destination); AtomicFile.TryDeleteDirectory(cacheDirectory); }
        }

        private static void Run(string operation, string source, string destination, int retries,
            Func<bool> cancelled, int timeoutMilliseconds)
        {
            if (timeoutMilliseconds <= 0) throw new ArgumentOutOfRangeException("timeoutMilliseconds");
            if (cancelled != null && cancelled()) throw new OperationCanceledException();
            source = Path.GetFullPath(source);
            destination = Path.GetFullPath(destination);
            if (!File.Exists(source)) throw new FileNotFoundException("Исходник Word не найден.", source);
            if (string.Equals(source, destination, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Нельзя заменять исходник результатом Word.");
            Directory.CreateDirectory(Path.GetDirectoryName(destination));
            // Staging is on the destination volume. Only the parent publishes output.
            string stagingDir = Path.Combine(Path.GetDirectoryName(destination), ".cu_word_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(stagingDir);
            string staging = Path.Combine(stagingDir, operation == "PDF" ? "result.pdf" : "result.txt");
            try
            {
                HashSet<int> baseline = new HashSet<int>();
                foreach (Process existing in Process.GetProcesses())
                {
                    using (existing) { try { baseline.Add(existing.Id); } catch (InvalidOperationException) { } }
                }
                using (KillJob job = new KillJob())
                using (Process child = new Process())
                using (ManualResetEvent outputClosed = new ManualResetEvent(false))
                {
                    ConcurrentQueue<string> messages = new ConcurrentQueue<string>();
                    child.StartInfo = new ProcessStartInfo
                    {
                        FileName = System.Windows.Forms.Application.ExecutablePath,
                        Arguments = WorkerFlag,
                        UseShellExecute = false,
                        CreateNoWindow = true,
                        RedirectStandardInput = true,
                        RedirectStandardOutput = true,
                        StandardOutputEncoding = Encoding.UTF8
                    };
                    child.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
                    {
                        if (e.Data == null) { try { outputClosed.Set(); } catch (ObjectDisposedException) { } }
                        else messages.Enqueue(e.Data);
                    };
                    bool started = false;
                    Stopwatch watch = Stopwatch.StartNew();
                    try
                    {
                        child.Start();
                        started = true;
                        job.Assign(child.Id); // Worker is waiting for the request, before any COM activation.
                        child.BeginOutputReadLine();
                        child.StandardInput.WriteLine(operation + "\t" + Encode(source) + "\t" + Encode(staging) + "\t" + Math.Max(1, Math.Min(10, retries)));
                        child.StandardInput.Flush();
                        bool success = false;
                        HashSet<int> claimed = new HashSet<int>();
                        while (true)
                        {
                            if (cancelled != null && cancelled()) throw new OperationCanceledException("Обработка Word отменена.");
                            if (watch.ElapsedMilliseconds >= timeoutMilliseconds)
                                throw new TimeoutException("Word превысил тайм-аут " + (timeoutMilliseconds / 1000) + " с.");
                            string message;
                            while (messages.TryDequeue(out message))
                            {
                                if (message.StartsWith("CLAIM ", StringComparison.Ordinal))
                                {
                                    int pid;
                                    if (!int.TryParse(message.Substring(6), out pid) || pid <= 0 || baseline.Contains(pid) || !claimed.Add(pid))
                                        throw new InvalidOperationException("Отказ: экземпляр Word не принадлежит заданию.");
                                    job.Assign(pid);
                                    child.StandardInput.WriteLine("OWNED");
                                    child.StandardInput.Flush();
                                }
                                else if (message == "OK") success = true;
                                else if (message.StartsWith("ERROR ", StringComparison.Ordinal))
                                    throw new InvalidOperationException(Decode(message.Substring(6)));
                                else throw new InvalidDataException("Некорректный ответ процесса Word.");
                            }
                            if (child.HasExited && outputClosed.WaitOne(0))
                            {
                                // An EOF may race the last queued line. Drain it before evaluating success.
                                if (!messages.IsEmpty) continue;
                                if (!success || child.ExitCode != 0)
                                    throw new InvalidOperationException("Процесс Word завершился без результата.");
                                break;
                            }
                            Thread.Sleep(25);
                        }
                    }
                    finally
                    {
                        // Close job before joining: this terminates only assigned processes.
                        job.Dispose();
                        if (started)
                        {
                            try { if (!child.HasExited) child.Kill(); } catch (InvalidOperationException) { }
                            child.WaitForExit(2000);
                        }
                    }
                }
                if (cancelled != null && cancelled()) throw new OperationCanceledException();
                if (!File.Exists(staging)) throw new InvalidDataException("Word не создал результат.");
                if (operation == "PDF")
                {
                    if (new FileInfo(staging).Length == 0) throw new InvalidDataException("Word создал пустой PDF.");
                    if (PdfEngine.IsAvailable() && PdfEngine.GetPageCount(staging) < 1)
                        throw new InvalidDataException("PDF Word не содержит страниц.");
                }
                AtomicFile.ReplaceFile(staging, destination);
            }
            finally { try { Directory.Delete(stagingDir, true); } catch (IOException) { } catch (UnauthorizedAccessException) { } }
        }

        private sealed class KillJob : IDisposable
        {
            [StructLayout(LayoutKind.Sequential)]
            private struct BasicLimits
            {
                public long ProcessTime, JobTime;
                public uint Flags;
                public UIntPtr MinWorking, MaxWorking;
                public uint ActiveProcesses;
                public UIntPtr Affinity;
                public uint Priority, Scheduling;
            }
            [StructLayout(LayoutKind.Sequential)]
            private struct IoCounters { public ulong ReadOps, WriteOps, OtherOps, ReadBytes, WriteBytes, OtherBytes; }
            [StructLayout(LayoutKind.Sequential)]
            private struct ExtendedLimits
            {
                public BasicLimits Basic;
                public IoCounters Io;
                public UIntPtr ProcessMemory, JobMemory, PeakProcess, PeakJob;
            }
            [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
            private static extern IntPtr CreateJobObject(IntPtr attributes, string name);
            [DllImport("kernel32.dll", SetLastError = true)]
            private static extern bool SetInformationJobObject(IntPtr job, int kind, ref ExtendedLimits info, uint length);
            [DllImport("kernel32.dll", SetLastError = true)]
            private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
            [DllImport("kernel32.dll", SetLastError = true)]
            private static extern IntPtr OpenProcess(uint rights, bool inherit, int pid);
            [DllImport("kernel32.dll")]
            private static extern bool CloseHandle(IntPtr handle);
            private IntPtr handle;
            private readonly List<IntPtr> processes = new List<IntPtr>();

            public KillJob()
            {
                handle = CreateJobObject(IntPtr.Zero, null);
                if (handle == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
                ExtendedLimits info = new ExtendedLimits();
                info.Basic.Flags = 0x2000;
                if (!SetInformationJobObject(handle, 9, ref info, (uint)Marshal.SizeOf(typeof(ExtendedLimits))))
                {
                    int error = Marshal.GetLastWin32Error();
                    Dispose();
                    throw new Win32Exception(error);
                }
            }
            public void Assign(int pid)
            {
                IntPtr process = OpenProcess(0x0101, false, pid); // SET_QUOTA | TERMINATE
                if (process == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
                if (!AssignProcessToJobObject(handle, process))
                {
                    int error = Marshal.GetLastWin32Error();
                    CloseHandle(process);
                    throw new Win32Exception(error);
                }
                processes.Add(process); // Retain process identity, not a reusable PID.
            }
            public void Dispose()
            {
                if (handle != IntPtr.Zero) { CloseHandle(handle); handle = IntPtr.Zero; }
                foreach (IntPtr process in processes) CloseHandle(process);
                processes.Clear();
            }
        }
    }
}
