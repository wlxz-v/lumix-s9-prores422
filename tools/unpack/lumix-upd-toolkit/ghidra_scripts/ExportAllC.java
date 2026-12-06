import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;
import ghidra.program.model.listing.FunctionManager;
import java.io.File;
import java.io.FileWriter;
import java.io.PrintWriter;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

public class ExportAllC extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        String outDirPath = (args.length > 0 && !args[0].isEmpty()) ? args[0] : "./decompiled";
        String outFileName = (args.length > 1 && !args[1].isEmpty()) ? args[1] : "program_all.c";
        int threads = Runtime.getRuntime().availableProcessors();
        if (args.length > 2 && !args[2].isEmpty()) {
            threads = Integer.parseInt(args[2]);
        } else if (System.getenv("GHIDRA_DECOMP_THREADS") != null) {
            threads = Integer.parseInt(System.getenv("GHIDRA_DECOMP_THREADS"));
        }
        threads = Math.max(1, threads);

        File outDir = new File(outDirPath);
        outDir.mkdirs();

        FunctionManager fm = currentProgram.getFunctionManager();
        int total = fm.getFunctionCount();
        println("Exporting " + total + " functions to " + outDirPath + "/" + outFileName + " using " + threads + " threads ...");

        List<Function> allFuncs = new ArrayList<>(total);
        FunctionIterator it = fm.getFunctions(true);
        while (it.hasNext() && !monitor.isCancelled()) {
            allFuncs.add(it.next());
        }

        final ThreadLocal<DecompInterface> localDecomp = ThreadLocal.withInitial(() -> {
            DecompInterface d = new DecompInterface();
            d.toggleSyntaxTree(false);
            d.toggleCCode(true);
            d.openProgram(currentProgram);
            return d;
        });
        final List<DecompInterface> allDecomps = java.util.Collections.synchronizedList(new ArrayList<>());

        ExecutorService pool = Executors.newFixedThreadPool(threads);
        int ok = 0, failed = 0;
        final int CHUNK_SIZE = 500;

        try (
            PrintWriter cOut = new PrintWriter(new FileWriter(new File(outDir, outFileName)));
            PrintWriter idxOut = new PrintWriter(new FileWriter(new File(outDir, "functions_index.txt")))
        ) {
            cOut.println("// Open Camera Firmware - Full Decompiled Program (" + currentProgram.getName() + ")");
            cOut.println("// Total functions: " + total);
            cOut.println();
            idxOut.println("# address\tsize\tname");

            for (int start = 0; start < allFuncs.size() && !monitor.isCancelled(); start += CHUNK_SIZE) {
                int end = Math.min(start + CHUNK_SIZE, allFuncs.size());
                List<Callable<String[]>> tasks = new ArrayList<>(end - start);
                for (int i = start; i < end; i++) {
                    final Function f = allFuncs.get(i);
                    tasks.add(() -> {
                        DecompInterface d = localDecomp.get();
                        if (!allDecomps.contains(d)) {
                            allDecomps.add(d);
                        }
                        long size = f.getBody().getNumAddresses();
                        String idxLine = "0x" + f.getEntryPoint().toString() + "\t" + size + "\t" + f.getName();
                        DecompileResults res = d.decompileFunction(f, 15, monitor);
                        if (res != null && res.decompileCompleted() && res.getDecompiledFunction() != null) {
                            String cCode = "// === " + f.getName() + " @ 0x" + f.getEntryPoint().toString() + " (size=" + size + ") ===\n"
                                    + res.getDecompiledFunction().getC();
                            return new String[] { idxLine, cCode, "1" };
                        } else {
                            String cCode = "// === FAILED: " + f.getName() + " @ 0x" + f.getEntryPoint().toString() + " ===";
                            return new String[] { idxLine, cCode, "0" };
                        }
                    });
                }

                List<Future<String[]>> futures = pool.invokeAll(tasks);
                for (Future<String[]> fut : futures) {
                    String[] r = fut.get();
                    idxOut.println(r[0]);
                    cOut.println(r[1]);
                    if ("1".equals(r[2])) ok++;
                    else failed++;
                }

                int pct = total > 0 ? (int)((end * 100L) / total) : 100;
                println("[PROGRESS] " + end + "/" + total + " (" + pct + "%)");
            }
        } finally {
            pool.shutdownNow();
            for (DecompInterface d : allDecomps) {
                d.dispose();
            }
        }
        println("Done! Decompiled OK=" + ok + ", Failed=" + failed);
    }
}
