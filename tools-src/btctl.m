// btctl: clean dual-path Bluetooth scanner/connector for OPD2513 macOS 27.3.
// Fixes vs v4:
// - Classic inquiry was set to 15s length but cancelled & recreated every 9s -> foundDevices always empty!
//   Now starts one 8s inquiry and NEVER cancels early; only starts another once isInquiring==NO.
// - BLE HID matching matches both "1812" UUID and localized "Human Interface Device" string + name hints.
// - Uses CoreBluetooth advertisement local name fallback so device names aren't all "(unnamed)".
// - Connects BLE HID/mouse candidates and keeps runloop alive long enough for bonding/pairing.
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

@interface BtPeripheralDelegate : NSObject <CBPeripheralDelegate>
@property (strong) CBPeripheral *peripheral;
@end
@implementation BtPeripheralDelegate
- (void)peripheral:(CBPeripheral *)peripheral didDiscoverServices:(NSError *)error {
    (void)error;
    printf("BT_BLE_SERVICES_DISCOVERED uuid=%s count=%lu\n",
           [peripheral.identifier.UUIDString UTF8String], (unsigned long)[peripheral.services count]);
    fflush(stdout);
}
@end

@interface BtScanner : NSObject <CBCentralManagerDelegate>
@property (strong) CBCentralManager *mgr;
@property (strong) NSMutableDictionary *bleSeen;
@property (strong) NSMutableDictionary *blePeriphByKey;
@property (strong) NSMutableDictionary *periphDelegates;
@property (strong) NSMutableSet *bleConnectedIds;
@property (strong) NSMutableDictionary *classicSeen;
@property (strong) IOBluetoothDeviceInquiry *curInq;
@property (strong) NSMutableArray *inqHold;
@property (assign) BOOL bleScanStarted;
@property (assign) double lastInqStart;
@property (assign) int inqRound;
@property (copy) NSString *mode;
@end

@implementation BtScanner
- (instancetype)initWithMode:(NSString *)mode {
    self = [super init];
    if (self) {
        _mode = [mode copy];
        _bleSeen = [NSMutableDictionary dictionary];
        _blePeriphByKey = [NSMutableDictionary dictionary];
        _periphDelegates = [NSMutableDictionary dictionary];
        _bleConnectedIds = [NSMutableSet set];
        _classicSeen = [NSMutableDictionary dictionary];
        _inqHold = [NSMutableArray array];
        _mgr = [[CBCentralManager alloc] initWithDelegate:self queue:nil];
    }
    return self;
}

- (void)centralManagerDidUpdateState:(CBCentralManager *)central {
    printf("BT_STATE=%ld\n", (long)central.state); fflush(stdout);
    if (central.state == CBManagerStatePoweredOn) [self startScans];
}

- (void)startScans {
    if (!self.bleScanStarted) {
        self.bleScanStarted = YES;
        NSDictionary *opts = @{ CBCentralManagerScanOptionAllowDuplicatesKey: @NO };
        [self.mgr scanForPeripheralsWithServices:nil options:opts];
        printf("BT_BLE_SCAN_STARTED\n"); fflush(stdout);
    }
    @try {
        NSArray *paired = [IOBluetoothDevice pairedDevices];
        for (IOBluetoothDevice *d in paired) {
            NSString *addr = [d addressString] ?: @"?";
            self.classicSeen[addr] = d;
            NSString *nm = [d name] ?: @"(unnamed)";
            printf("BT_PAIRED_DEV name=%s addr=%s major=%lu minor=%lu connected=%d\n",
                   [nm UTF8String], [addr UTF8String],
                   (unsigned long)[d getDeviceClassMajor], (unsigned long)[d getDeviceClassMinor],
                   [d isConnected] ? 1 : 0);
            fflush(stdout);
        }
    } @catch (NSException *ex) {
        printf("BT_PAIRED_EXC=%s\n", [[ex name] UTF8String]); fflush(stdout);
    }
}

- (void)pollClassic {
    @try {
        double now = [[NSDate date] timeIntervalSince1970];
        if (self.curInq && ![self.curInq isInquiring] && self.lastInqStart > 0) {
            // Finished naturally: harvest final foundDevices list.
            NSArray *devs = [self.curInq foundDevices] ?: @[];
            [self recordClassicDevices:devs];
            printf("BT_CLASSIC_INQUIRY_DONE round=%d found=%lu\n", self.inqRound, (unsigned long)devs.count);
            fflush(stdout);
            self.curInq = nil;
            self.lastInqStart = 0;
        }
        // Restart at most every 10s (8s inquiry + settle), never cancel a running inquiry!
        if (!self.curInq && now - self.lastInqStart >= 10.0) {
            IOBluetoothDeviceInquiry *inq = [[IOBluetoothDeviceInquiry alloc] init];
            [self.inqHold addObject:inq];
            while ([self.inqHold count] > 2) [self.inqHold removeObjectAtIndex:0];
            [inq setInquiryLength:8];
            IOReturn rc = [inq start];
            self.inqRound++;
            printf("BT_CLASSIC_START_ONCE round=%d rc=0x%x len=8\n", self.inqRound, (unsigned int)rc);
            fflush(stdout);
            if (rc == 0) {
                self.curInq = inq;
                self.lastInqStart = now;
            } else {
                self.lastInqStart = now - 7.0; // retry in 3s on transient busy
            }
        } else if (self.curInq) {
            // Some IOBluetooth implementations also populate foundDevices incrementally:
            [self recordClassicDevices:(self.curInq.foundDevices ?: @[])];
        }
    } @catch (NSException *ex) {
        printf("BT_CLASSIC_POLL_EXC=%s\n", [[ex name] UTF8String]); fflush(stdout);
    }
}

- (void)recordClassicDevices:(NSArray *)devs {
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
                BOOL looksMouse = (maj == 5 && (minr == 10 || minr == 11 || minr == 12)) ||
                                  [low containsString:@"mouse"] || [nm containsString:@"鼠标"] || [low containsString:@"logi"];
                if (looksMouse) {
                    IOReturn orc = [d openConnection];
                    printf("BT_CLASSIC_OPEN name=%s addr=%s rc=0x%x\n", [nm UTF8String], [addr UTF8String], (unsigned int)orc);
                    fflush(stdout);
                }
            }
        }
    }
}

- (void)centralManager:(CBCentralManager *)central didDiscoverPeripheral:(CBPeripheral *)peripheral advertisementData:(NSDictionary<NSString *,id> *)advertisementData RSSI:(NSNumber *)RSSI {
    NSString *key = peripheral.identifier.UUIDString;
    BOOL isNew = (self.bleSeen[key] == nil);
    self.bleSeen[key] = @(1);
    self.blePeriphByKey[key] = peripheral;
    NSArray *svcs = advertisementData[CBAdvertisementDataServiceUUIDsKey] ?: @[];
    NSMutableArray *ss = [NSMutableArray array];
    BOOL hasHid = NO;
    for (id u in svcs) {
        NSString *us = [u description];
        [ss addObject:us];
        NSString *up = [us uppercaseString];
        if ([up containsString:@"1812"] || [up rangeOfString:@"HUMAN INTERFACE DEVICE" options:NSCaseInsensitiveSearch].location != NSNotFound) hasHid = YES;
    }
    NSString *nm = peripheral.name ?: advertisementData[CBAdvertisementDataLocalNameKey] ?: @"(unnamed)";
    NSString *low = [nm lowercaseString];
    if ([low containsString:@"mouse"] || [nm containsString:@"鼠标"] || [low containsString:@"keyboard"] || [nm containsString:@"键盘"] || [low containsString:@"logi"]) hasHid = YES;
    if (isNew) {
        printf("BT_BLE_DEV name=%s hexname=%s uuid=%s rssi=%d services=%s hid=%d\n",
               [nm UTF8String], [hexOfStr(nm) UTF8String], [key UTF8String], [RSSI intValue], [[ss componentsJoinedByString:@","] UTF8String], hasHid ? 1 : 0);
        fflush(stdout);
    }
    if ([self.mode isEqualToString:@"auto"] && hasHid && ![self.bleConnectedIds containsObject:key] && self.mgr.state == CBManagerStatePoweredOn) {
        [self.bleConnectedIds addObject:key];
        printf("BT_BLE_CONNECTING uuid=%s name=%s\n", [key UTF8String], [nm UTF8String]); fflush(stdout);
        [central connectPeripheral:peripheral options:nil];
    }
}

- (void)centralManager:(CBCentralManager *)central didConnectPeripheral:(CBPeripheral *)peripheral {
    (void)central;
    printf("BT_CONNECTED uuid=%s name=%s\n", [peripheral.identifier.UUIDString UTF8String], (peripheral.name ?: @"").UTF8String);
    fflush(stdout);
    BtPeripheralDelegate *pd = [[BtPeripheralDelegate alloc] init];
    pd.peripheral = peripheral;
    self.periphDelegates[peripheral.identifier.UUIDString] = pd;
    peripheral.delegate = pd;
    [peripheral discoverServices:nil];
}

- (void)centralManager:(CBCentralManager *)central didFailToConnectPeripheral:(CBPeripheral *)peripheral error:(NSError *)error {
    (void)central;
    printf("BT_CONNECT_FAIL uuid=%s err=%s\n", [peripheral.identifier.UUIDString UTF8String], error ? [[error localizedDescription] UTF8String] : "unknown");
    fflush(stdout);
}

- (void)centralManager:(CBCentralManager *)central didDisconnectPeripheral:(CBPeripheral *)peripheral error:(NSError *)error {
    (void)central; (void)error;
    printf("BT_DISCONNECTED uuid=%s\n", [peripheral.identifier.UUIDString UTF8String]); fflush(stdout);
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        double sec = argc > 1 ? atof(argv[1]) : 14.0;
        if (sec < 4.0) sec = 4.0;
        NSString *mode = argc > 2 ? [NSString stringWithUTF8String:argv[2]] : @"auto";
        BtScanner *s = [[BtScanner alloc] initWithMode:mode];
        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:sec];
        while ([end timeIntervalSinceNow] > 0) {
            [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.5]];
            [s pollClassic];
        }
        if (s.curInq) [s.curInq stop];
        printf("BT_SUMMARY ble=%lu classic=%lu mode=%s\n",
               (unsigned long)[s.bleSeen count], (unsigned long)[s.classicSeen count], [mode UTF8String]);
        fflush(stdout);
    }
    return 0;
}
