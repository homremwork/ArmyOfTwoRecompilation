// Java 17+ source-file mode. Independent SunEC provider, no third-party jars.
// This checks the Windows file and packet conventions, not a Windows runtime.
import java.math.BigInteger;
import java.nio.ByteBuffer;
import java.nio.file.*;
import java.security.*;
import java.security.interfaces.*;
import java.security.spec.*;
import java.util.*;

class Interop {
    static final HexFormat hex = HexFormat.of();
    static final String prefix = "ao2-identity-p256 4543533220000000";
    static final String algorithm = "SHA256withECDSAinP1363Format";

    static void check(boolean ok) {
        if (!ok) throw new AssertionError();
    }

    static byte[] fixed(BigInteger i) {
        byte[] bytes = i.toByteArray(), out = new byte[32];
        int n = Math.min(32, bytes.length);
        System.arraycopy(bytes, bytes.length - n, out, 32 - n, n);
        return out;
    }

    static byte[] xy(KeyPair pair) {
        ECPoint point = ((ECPublicKey)pair.getPublic()).getW();
        return ByteBuffer.allocate(64).put(fixed(point.getAffineX())).put(fixed(point.getAffineY())).array();
    }

    static byte[] payload(byte[] publicKey) {
        return ("AO2I1 HELLO\nname=Test\npk=" + hex.formatHex(publicKey) + "\nts=1700000000\n")
            .getBytes(java.nio.charset.StandardCharsets.US_ASCII);
    }

    static String run(String program, Path dir, KeyPair peer, boolean accept) throws Exception {
        byte[] key = xy(peer);
        Signature sig = Signature.getInstance(algorithm, "SunEC");
        sig.initSign(peer.getPrivate());
        sig.update(payload(key));
        Process process = new ProcessBuilder(program, "--interop")
            .directory(dir.toFile()).redirectError(ProcessBuilder.Redirect.INHERIT).start();
        try (var input = process.getOutputStream()) {
            if (accept) {
                input.write(key);
                input.write(sig.sign());
            }
        }
        String text = new String(process.getInputStream().readAllBytes()).strip();
        check(process.waitFor() == (accept ? 0 : 2));
        if (!accept) return "";
        String[] parts = text.split(" ");
        check(parts.length == 6);
        byte[] pub = hex.parseHex(parts[0]);
        ECPoint point = new ECPoint(new BigInteger(1, pub, 0, 32), new BigInteger(1, pub, 32, 32));
        ECPublicKeySpec spec = new ECPublicKeySpec(point, ((ECPublicKey)peer.getPublic()).getParams());
        sig.initVerify(KeyFactory.getInstance("EC", "SunEC").generatePublic(spec));
        sig.update(payload(pub));
        check(sig.verify(hex.parseHex(parts[1])));
        byte[] id = MessageDigest.getInstance("SHA-256").digest(pub);
        check(parts[2].equals(hex.formatHex(id, 0, 16)));
        long first = ByteBuffer.wrap(id).getLong();
        check(parts[4].equals(Long.toHexString(0x0009000000000000L | (first & 0x0000fffffffffff0L))));
        String code = "";
        for (int i = 0; i < 8; ++i) {
            if (i == 4) code += "-";
            code += "0123456789ABCDEFGHJKMNPQRSTVWXYZ".charAt((int)((first >>> (59 - 5 * i)) & 31));
        }
        check(parts[3].equals(code));
        return parts[0] + ":" + parts[5];
    }

    public static void main(String[] args) throws Exception {
        var gen = KeyPairGenerator.getInstance("EC", "SunEC");
        gen.initialize(new ECGenParameterSpec("secp256r1"));
        KeyPair peer = gen.generateKeyPair();
        Path dir = Files.createTempDirectory(Path.of(".").toAbsolutePath(), "interop-");
        try {
            String id = run(args[0], dir, peer, true);
            Path file = dir.resolve("settings/identity.key");
            String made = Files.readString(file).strip();
            check(made.length() == prefix.length() + 192 && made.startsWith(prefix + id.substring(0,128)));
            check(id.equals(run(args[0], dir, peer, true)));

            KeyPair migrated = gen.generateKeyPair();
            String pub = hex.formatHex(xy(migrated));
            String scalar = hex.formatHex(fixed(((ECPrivateKey)migrated.getPrivate()).getS()));
            Files.writeString(file, prefix + pub + scalar + "\r\n");
            check(run(args[0], dir, peer, true).startsWith(pub + ":"));
            // A mismatched pair and malformed header must both be rejected and left untouched.
            for (String invalid : List.of(prefix + hex.formatHex(xy(peer)) + scalar, "bad")) {
                Files.writeString(file, invalid);
                run(args[0], dir, peer, false);
                check(Files.readString(file).equals(invalid));
            }
            System.out.println("SunEC <-> OpenSSL raw P-256, IDs, key reload, ECS2/CRLF import and invalid files passed");
        } finally {
            try (var paths = Files.walk(dir)) {
                for (Path path : paths.sorted(Comparator.reverseOrder()).toList()) Files.delete(path);
            }
        }
    }
}
