// Dual-path Bluetooth scanner/connector for OPD2513 macOS 27.3:
// - CoreBluetooth BLE scan/connect (BLE HID mice)
// - IOBluetoothDeviceInquiry classic BR/EDR inquiry (classic Bluetooth mice) via foundDevices polling
// Usage: btctl [seconds] [scan|auto]   (default: btctl 12 auto)
#import <Foundation/Foundation.h>
#import <CoreBluetooth/CoreBluetooth.h>
#import <IOBluetooth/IOBluetooth.h>
#include <IOKit/IOReturn.h>

static NSString *hexOfStr(NSString *s) {
    if (!s) return @"";
    NSData *d = [s dataUsingEncoding:NSUTF8StringEncoding];
    const unsigned char *p = (const unsigned char *)[d bytes];
    NSMutableString *m = [NSMutableString string];
    for (NSUInteger i = 0; i < [d length]; i++) [m appendFormat:@"%02x", p[i]];
    return m;
}

@interface BtScanner : NSObject <CBCentralManagerDelegate>
@property (strong) CBCentralManager *mgr;
@property (strong) NSMutableDictionary *bleSeen;       // uuid -> CBPeripheral
@property (strong) NSMutableSet *bleConnectedIds;
@property (strong) NSMutableDictionary *classicSeen;   // addr -> IOBluetoothDevice
@property (assign) BOOL bleScanStarted;
@property (assign) BOOL classicStarted;
@property (copy) NSString *mode;
@property (assign) double budget;
@end

@implementation BtScanner
- (instancetype)initWithMode:(NSString *)mode budget:(double)budget {
    self = [super init];
    if (self) {
        _mode = [mode copy];
        _budget = budget;
        _bleSeen = [NSMutableDictionary dictionary];
        _bleConnectedIds = [NSMutableSet set];
        _classicSeen = [NSMutableDictionary dictionary];
        _mgr = [[CBCentralManager alloc] initWithDelegate:self queue:nil];
    }
    return self;
}

- (void)centralManagerDidUpdateState:(CBCentralManager *)central {
    printf("BT_STATE=%ld\n", (long)central.state); fflush(stdout);
    if (central.state == CBManagerStatePoweredOn) {
        [self startScans];
    }
}

- (void)startScans {
    if (!self.bleScanStarted) {
        self.bleScanStarted = YES;
        NSDictionary *opts = @{ CBCentralManagerScanOptionAllowDuplicatesKey: @NO };
        [self.mgr scanForPeripheralsWithServices:nil options:opts];
        printf("BT_BLE_SCAN_STARTED\n"); fflush(stdout);
    }
    if (!self.classicStarted) {
        self.classicStarted = YES;
        @try {
            IOBluetoothDeviceInquiry *inq = [[IOBluetoothDeviceInquiry alloc] init];
            if (inq) {
                IOReturn rc = [inq start];
                printf("BT_CLASSIC_INQUIRY_START_RC=%d\n", (int)rc); fflush(stdout);
                // Keep inquiry alive in associated dictionary
                static NSMutableArray *sInquiries = nil;
                if (!sInquiries) sInquiries = [NSMutableArray array];
                [sInquiries addObject:inq];
            }
        } @catch (NSException *ex) {
            printf("BT_CLASSIC_EXC=%s\n", [[ex name] UTF8String]); fflush(stdout);
        }
        // Also print already paired devices immediately
        @try {
            NSArray *paired = [IOBluetoothDevice pairedDevices];
            for (IOBluetoothDevice *d in paired) {
                NSString *addr = [d addressString] ?: @"?";
                if (!self.classicSeen[addr]) {
                    self.classicSeen[addr] = d;
                    NSString *nm = [d name] ?: @"(unnamed)";
                    BOOL isP = [d respondsToSelector:@selector(getIsPaired)] ? ([d getIsPaired] ? YES : NO) : YES;
                    printf("BT_PAIRED_DEV name=%s hexname=%s addr=%s major=%lu minor=%lu paired=%d\n",
                           [nm UTF8String], [hexOfStr(nm) UTF8String], [addr UTF8String],
                           (unsigned long)[d getDeviceClassMajor], (unsigned long)[d getDeviceClassMinor], isP ? 1 : 0);
                    fflush(stdout);
                }
            }
        } @catch (NSException *ex) {
            printf("BT_PAIRED_EXC=%s\n", [[ex name] UTF8String]); fflush(stdout);
        }
    }
}

- (void)pollClassic {
    // Re-collect all active inquiries via a fresh quick inquiry if previous one expired and we still have budget
    @try {
        // Get all known nearby devices from IOBluetoothDeviceInquiry created each poll if needed
        // Keep simple: inspect the static array by re-creating a short-lived query against IOBluetoothDevice lastDiscoveredDevices? Not needed;
        // instead run one inquiry per 8s slice.
        static IOBluetoothDeviceInquiry *curInq = nil;
        static double lastStart = 0;
        NSDate *nowD = [NSDate date];
        double now = [nowD timeIntervalSince1970];
        if (!curInq || now - lastStart >= 7.0) {
            if (curInq) { [curInq stop]; }
            curInq = [[IOBluetoothDeviceInquiry alloc] init];
            IOReturn rc = [curInq start];
            lastStart = now;
            printf("BT_CLASSIC_POLL_START rc=%d\n", (int)rc); fflush(stdout);
        }
        NSArray *devs = [curInq foundDevices] ?: @[];
        for (IOBluetoothDevice *d in devs) {
            NSString *addr = [d addressString] ?: @"?";
            if (!self.classicSeen[addr]) {
                self.classicSeen[addr] = d;
                NSString *nm = [d name] ?: @"(unnamed)";
                unsigned long maj = (unsigned long)[d getDeviceClassMajor];
                unsigned long minr = (unsigned long)[d getDeviceClassMinor];
                printf("BT_CLASSIC_DEV name=%s hexname=%s addr=%s major=%lu minor=%lu\n",
                       [nm UTF8String], [hexOfStr(nm) UTF8String], [addr UTF8String], maj, minr);
                fflush(stdout);
                if ([self.mode isEqualToString:@"auto"]) {
                    NSString *low = [nm lowercaseString];
                    BOOL looksMouse = (maj == 5 && (minr == 11 || minr == 10 || minr == 12)) ||
                                      [low containsString:@"mouse"] || [nm containsString:@"鼠标"] || [low containsString:@"logi"];
                    if (looksMouse) {
                        IOReturn orc = [d openConnection];
                        printf("BT_CLASSIC_OPEN name=%s addr=%s rc=%d\n", [nm UTF8String], [addr UTF8String], (int)orc);
                        fflush(stdout);
                    }
                }
            }
        }
    } @catch (NSException *ex) {
        printf("BT_CLASSIC_POLL_EXC=%s\n", [[ex name] UTF8String]); fflush(stdout);
    }
}

- (void)centralManager:(CBCentralManager *)central didDiscoverPeripheral:(CBPeripheral *)peripheral advertisementData:(NSDictionary<NSString *,id> *)advertisementData RSSI:(NSNumber *)RSSI {
    NSString *key = peripheral.identifier.UUIDString;
    BOOL isNew = (self.bleSeen[key] == nil);
    self.bleSeen[key] = peripheral;
    NSArray *svcs = advertisementData[CBAdvertisementDataServiceUUIDsKey] ?: @[];
    NSMutableArray *ss = [NSMutableArray array];
    for (id u in svcs) [ss addObject:[u description]];
    NSString *nm = peripheral.name ?: advertisementData[CBAdvertisementDataLocalNameKey] ?: @"(unnamed)";
    if (isNew) {
        printf("BT_BLE_DEV name=%s hexname=%s uuid=%s rssi=%d services=%s\n",
               [nm UTF8String], [hexOfStr(nm) UTF8String], [key UTF8String], [RSSI intValue], [[ss componentsJoinedByString:@","] UTF8String]);
        fflush(stdout);
    }
    BOOL hasHid = NO;
    for (id u in svcs) {
        NSString *us = [u description];
        if ([us containsString:@"1812"]) hasHid = YES;
    }
    NSString *low = [nm lowercaseString];
    BOOL mouseLike = hasHid || [low containsString:@"mouse"] || [nm containsString:@"鼠标"] || [low containsString:@"m650"] || [low containsString:@"mx "];
    if ([self.mode isEqualToString:@"auto"] && mouseLike && ![self.bleConnectedIds containsObject:key] && self.mgr.state == CBManagerStatePoweredOn) {
        [self.bleConnectedIds addObject:key];
        printf("BT_BLE_CONNECTING uuid=%s name=%s\n", [key UTF8String], [nm UTF8String]); fflush(stdout);
        [self.mgr connectPeripheral:peripheral options:nil];
    }
}

- (void)centralManager:(CBCentralManager *)central didConnectPeripheral:(CBPeripheral *)peripheral {
    printf("BT_CONNECTED uuid=%s name=%s\n", [peripheral.identifier.UUIDString UTF8String], (peripheral.name ?: @"") .UTF8String); fflush(stdout);
    peripheral.delegate = nil;
}

- (void)centralManager:(CBCentralManager *)central didFailToConnectPeripheral:(CBPeripheral *)peripheral error:(NSError *)error {
    printf("BT_CONNECT_FAIL uuid=%s err=%s\n", [peripheral.identifier.UUIDString UTF8String], error ? [[error localizedDescription] UTF8String] : "unknown"); fflush(stdout);
}

- (void)centralManager:(CBCentralManager *)central didDisconnectPeripheral:(CBPeripheral *)peripheral error:(NSError *)error {
    printf("BT_DISCONNECTED uuid=%s\n", [peripheral.identifier.UUIDString UTF8String]); fflush(stdout);
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        double sec = argc > 1 ? atof(argv[1]) : 12.0;
        if (sec < 4.0) sec = 4.0;
        NSString *mode = argc > 2 ? [NSString stringWithUTF8String:argv[2]] : @"auto";
        BtScanner *s = [[BtScanner alloc] initWithMode:mode budget:sec];
        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:sec];
        // Start classic inquiry immediately regardless of CoreBluetooth TCC state
        [s pollClassic];
        while ([end timeIntervalSinceNow] > 0) {
            [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.5]];
            [s pollClassic];
        }
        @try {
            NSArray *conn = [IOBluetoothDevice connectedDevices];
            for (IOBluetoothDevice *d in conn) {
                NSString *nm = [d name] ?: @"?";
                printf("BT_CLASSIC_CONNECTED_DEV name=%s addr=%s\n", [nm UTF8String], [[d addressString] ?: @"?" UTF8String]);
            }
        } @catch (NSException *ex) { printf("BT_CONN_EXC=%s\n", [[ex name] UTF8String]); }
        printf("BT_SUMMARY ble=%lu classic=%lu mode=%s\n",
               (unsigned long)[s.bleSeen count], (unsigned long)[s.classicSeen count], [mode UTF8String]);
        fflush(stdout);
    }
    return 0;
}
