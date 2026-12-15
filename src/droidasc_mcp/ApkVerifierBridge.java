import com.android.apksig.ApkVerifier;
import com.android.apksig.apk.ApkFormatException;
import com.android.apksig.apk.MinSdkVersionException;

import java.io.File;
import java.security.MessageDigest;
import java.security.cert.X509Certificate;
import java.util.HexFormat;
import java.util.TreeSet;

class ApkVerifierBridge {
    public static void main(String[] args) throws Exception {
        ApkVerifier.Builder builder = new ApkVerifier.Builder(new File(args[0]));
        if (!args[1].isEmpty()) builder.setMinCheckedPlatformVersion(Integer.parseInt(args[1]));
        if (!args[2].isEmpty()) builder.setMaxCheckedPlatformVersion(Integer.parseInt(args[2]));
        boolean checkV4 = args.length > 3;
        if (checkV4) builder.setV4SignatureFile(new File(args[3]));
        ApkVerifier.Result result;
        try {
            result = builder.build().verify();
        } catch (MinSdkVersionException e) {
            System.out.println("{\"outcome\":\"unsupported_manifest_sdk\"}");
            return;
        } catch (ApkFormatException e) {
            System.out.println("{\"outcome\":\"apk_format_error\"}");
            return;
        } catch (IllegalArgumentException e) {
            System.out.println("{\"outcome\":\"backend_rejected_input\"}");
            return;
        }

        TreeSet<String> issues = new TreeSet<>();
        for (ApkVerifier.IssueWithParams issue : result.getAllErrors()) {
            issues.add(issue.getIssue().name());
        }
        boolean v4SignerErrors = false;
        if (checkV4) {
            // Some SDK versions omit per-signer v4 errors from the overall verdict.
            for (ApkVerifier.Result.V4SchemeSignerInfo signer : result.getV4SchemeSigners()) {
                for (ApkVerifier.IssueWithParams issue : signer.getErrors()) {
                    issues.add(issue.getIssue().name());
                    v4SignerErrors = true;
                }
            }
        }
        boolean verified = result.isVerified() && !v4SignerErrors;
        TreeSet<String> signers = new TreeSet<>();
        TreeSet<String> v1Signers = new TreeSet<>();
        if (verified && (!checkV4 || result.isVerifiedUsingV4Scheme())) {
            MessageDigest sha = MessageDigest.getInstance("SHA-256");
            for (X509Certificate cert : result.getSignerCertificates()) {
                signers.add(HexFormat.of().formatHex(sha.digest(cert.getEncoded())));
            }
            if (result.isVerifiedUsingV1Scheme()) {
                for (ApkVerifier.Result.V1SchemeSignerInfo signer : result.getV1SchemeSigners()) {
                    X509Certificate cert = signer.getCertificate();
                    if (cert != null && !signer.containsErrors()) {
                        v1Signers.add(HexFormat.of().formatHex(sha.digest(cert.getEncoded())));
                    }
                }
            }
        }
        // Only enum names, booleans and generated hex reach stdout; DNs and ZIP names do not.
        System.out.println("{\"outcome\":\"" + (verified ? "verified" : "failed") + "\""
                + ",\"verified_schemes\":{\"v1\":" + result.isVerifiedUsingV1Scheme()
                + ",\"v2\":" + result.isVerifiedUsingV2Scheme()
                + ",\"v3\":" + result.isVerifiedUsingV3Scheme()
                + ",\"v3.1\":" + result.isVerifiedUsingV31Scheme()
                + (checkV4 ? ",\"v4\":"
                        + (verified && result.isVerifiedUsingV4Scheme()) : "") + "}"
                + ",\"signer_certificate_sha256\":" + strings(signers)
                + ",\"v1_signer_certificate_sha256\":" + strings(v1Signers)
                + ",\"issue_codes\":" + strings(issues) + "}");
    }

    private static String strings(TreeSet<String> values) {
        return values.isEmpty() ? "[]" : "[\"" + String.join("\",\"", values) + "\"]";
    }
}
