import com.android.bundle.Commands.ApkDescription;
import com.android.bundle.Commands.BuildApksResult;
import com.android.bundle.Devices.DeviceSpec;
import com.android.tools.build.bundletool.commands.ExtractApksCommand;
import com.android.tools.build.bundletool.device.DeviceSpecParser;
import com.android.tools.build.bundletool.model.ZipPath;
import com.android.tools.build.bundletool.model.exceptions.IncompatibleDeviceException;
import com.android.tools.build.bundletool.model.exceptions.InvalidCommandException;
import com.android.tools.build.bundletool.model.utils.ResultUtils;
import com.google.common.collect.ImmutableSet;
import com.google.gson.Gson;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;

class DeviceSplitsBridge {
    private static void emit(Map<String, ?> result) throws java.io.IOException {
        System.out.write(new Gson().toJson(result).getBytes(StandardCharsets.UTF_8));
    }

    private static void checkPaths(List<ApkDescription> descriptions) {
        for (ApkDescription description : descriptions) {
            String path = description.getPath();
            if (path.isEmpty() || path.indexOf('\\') >= 0 || path.chars().anyMatch(c -> c < 32)
                    || (path.length() >= 2 && path.charAt(1) == ':')
                    || !ZipPath.create(path).toString().equals(path)) {
                throw new IllegalArgumentException("Noncanonical APK path");
            }
        }
    }

    public static void main(String[] args) throws java.io.IOException {
        Path tocDirectory = Path.of(args[0]);
        DeviceSpec spec;
        try {
            spec = DeviceSpecParser.parseDeviceSpec(Path.of(args[1]));
        } catch (RuntimeException exception) {
            emit(Map.of("outcome", "invalid_device_spec"));
            return;
        }
        try {
            BuildApksResult toc = ResultUtils.readTableOfContents(tocDirectory);
            toc.getVariantList().forEach(variant -> variant.getApkSetList().forEach(
                    set -> checkPaths(set.getApkDescriptionList())));
            toc.getAssetSliceSetList().forEach(set -> checkPaths(set.getApkDescriptionList()));
        } catch (RuntimeException exception) {
            emit(Map.of("outcome", "invalid_apks_toc"));
            return;
        }
        try {
            // Directory input only returns resolved Paths. It never opens or extracts APKs.
            var command = ExtractApksCommand.builder().setApksArchivePath(tocDirectory)
                    .setDeviceSpec(spec);
            if (args.length > 2) {
                command.setModules(ImmutableSet.copyOf(Arrays.asList(args).subList(2, args.length)));
            }
            List<String> paths = new ArrayList<>();
            for (Path match : command.build().execute()) {
                Path relative = tocDirectory.relativize(match);
                List<String> parts = new ArrayList<>();
                relative.forEach(part -> parts.add(part.toString()));
                paths.add(String.join("/", parts));
            }
            emit(Map.of("outcome", "matched", "paths", paths));
        } catch (IncompatibleDeviceException exception) {
            emit(Map.of("outcome", "no_compatible_splits"));
        } catch (InvalidCommandException exception) {
            emit(Map.of("outcome", "invalid_split_modules"));
        } catch (RuntimeException exception) {
            emit(Map.of("outcome", "split_selection_failed"));
        }
    }
}
