import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gombos_core/gombos_core.dart';

/// The jobber app. Everything it shows lives in gombos_core.
GombosApp buildApp({
  DeviceDescription device = const DeviceDescription.unknown(),
  List<Override> overrides = const [],
}) =>
    GombosApp(role: AppRole.jobber, device: device, overrides: overrides);

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(buildApp(device: await DeviceDescription.detect()));
}
