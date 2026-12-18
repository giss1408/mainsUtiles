import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gombos_core/gombos_core.dart';

import 'device_capture.dart';

/// The householder app. Its screens live in gombos_core; the camera and
/// the GPS, which only this app needs, are supplied here.
GombosApp buildApp({
  DeviceDescription device = const DeviceDescription.unknown(),
  List<Override> overrides = const [],
}) =>
    GombosApp(
      role: AppRole.householder,
      device: device,
      overrides: [
        photoCaptureProvider.overrideWithValue(CameraPhotoCapture()),
        positionReaderProvider.overrideWithValue(GeolocatorPositionReader()),
        ...overrides,
      ],
    );

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(buildApp(device: await DeviceDescription.detect()));
}
