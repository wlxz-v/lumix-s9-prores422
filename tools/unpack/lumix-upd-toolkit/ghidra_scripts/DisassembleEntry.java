// DisassembleEntry.java — Pre-script to seed disassembly at the binary's base/entry address
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;

public class DisassembleEntry extends GhidraScript {
    @Override
    public void run() throws Exception {
        try {
            setAnalysisOption(currentProgram, "Aggressive Instruction Finder", "true");
        } catch (Exception ignored) {}
        Address entry = currentProgram.getMinAddress();
        if (entry != null) {
            disassemble(entry);
            createFunction(entry, "entry");
        }
        if (currentProgram.getLanguage().getLanguageID().toString().contains("Fujitsu")) {
            byte[] pat = new byte[] { 0x17, (byte) 0x81 };
            Address addr = currentProgram.getMinAddress();
            while (addr != null && !monitor.isCancelled()) {
                addr = currentProgram.getMemory().findBytes(addr, pat, null, true, monitor);
                if (addr == null) break;
                if ((addr.getOffset() & 1) == 0) {
                    disassemble(addr);
                    createFunction(addr, null);
                }
                addr = addr.add(2);
            }
        }
    }
}
