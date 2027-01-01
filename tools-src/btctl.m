// Minimal CoreBluetooth scanner / optional HID auto-connect helper for headless pairing diagnostics.
#import <Foundation/Foundation.h>
#import <CoreBluetooth/CoreBluetooth.h>
#include <stdio.h>
#include <stdlib.h>

@interface BtCtl : NSObject <CBCentralManagerDelegate>
@property (nonatomic, strong) CBCentralManager *mgr;
@property (nonatomic, assign) NSInteger discovered;
@property (nonatomic, assign) NSInteger connected;
@property (nonatomic, strong) NSMutableSet<NSUUID *> *connectedIds;
@property (nonatomic, copy) NSString *mode;
@end

@implementation BtCtl
- (void)centralManagerDidUpdateState:(CBCentralManager *)central {
    printf("BT_STATE=%ld\n", (long)central.state);
    fflush(stdout);
    if (central.state == CBManagerStatePoweredOn) {
        [central scanForPeripheralsWithServices:nil options:@{CBCentralManagerScanOptionAllowDuplicatesKey: @NO}];
        printf("BT_SCAN_STARTED=1\n");
        fflush(stdout);
    }
}

- (void)centralManager:(CBCentralManager *)central
 didDiscoverPeripheral:(CBPeripheral *)peripheral
     advertisementData:(NSDictionary<NSString *, id> *)advertisementData
                  RSSI:(NSNumber *)RSSI {
    self.discovered++;
    NSArray *uuids = advertisementData[CBAdvertisementDataServiceUUIDsKey];
    NSString *svc = uuids.count ? [uuids componentsJoinedByString:@","] : @"";
    const char *nm = peripheral.name ? peripheral.name.UTF8String : "-";
    printf("BT_DEV name=%s uuid=%s rssi=%d services=%s\n",
           nm ? nm : "-", peripheral.identifier.UUIDString.UTF8String, RSSI.intValue, svc.UTF8String);
    fflush(stdout);
    if ([self.mode isEqualToString:@"auto"] && self.connected < 2 && ![self.connectedIds containsObject:peripheral.identifier]) {
        BOOL isHid = NO;
        for (CBUUID *u in uuids) {
            if ([u.UUIDString isEqualToString:@"1812"]) { isHid = YES; break; }
        }
        NSString *name = peripheral.name ?: @"";
        BOOL mouseName = [name rangeOfString:@"mouse" options:NSCaseInsensitiveSearch].location != NSNotFound;
        if (isHid || mouseName) {
            [self.connectedIds addObject:peripheral.identifier];
            self.connected++;
            printf("BT_AUTO_CONNECT name=%s\n", name.UTF8String ?: "mouse");
            fflush(stdout);
            [central connectPeripheral:peripheral options:nil];
        }
    }
}

- (void)centralManager:(CBCentralManager *)central didConnectPeripheral:(CBPeripheral *)peripheral {
    printf("BT_CONNECTED uuid=%s name=%s\n", peripheral.identifier.UUIDString.UTF8String, (peripheral.name ?: @"-").UTF8String ?: "-");
    fflush(stdout);
}

- (void)centralManager:(CBCentralManager *)central didFailToConnectPeripheral:(CBPeripheral *)peripheral error:(NSError *)error {
    printf("BT_CONNECT_FAIL code=%ld desc=%s\n", (long)error.code, (error.localizedDescription ?: @"-").UTF8String ?: "-");
    fflush(stdout);
}

- (void)centralManager:(CBCentralManager *)central didDisconnectPeripheral:(CBPeripheral *)peripheral error:(NSError *)error {
    printf("BT_DISCONNECTED name=%s\n", (peripheral.name ?: @"-").UTF8String ?: "-");
    fflush(stdout);
}

- (void)runForSeconds:(int)sec mode:(NSString *)m {
    self.mode = m;
    self.connectedIds = [NSMutableSet new];
    self.mgr = [[CBCentralManager alloc] initWithDelegate:self queue:nil options:nil];
    NSDate *until = [NSDate dateWithTimeIntervalSinceNow:(NSTimeInterval)sec];
    [[NSRunLoop currentRunLoop] runUntilDate:until];
    [self.mgr stopScan];
    printf("BT_SUMMARY discovered=%ld connected=%ld\n", (long)self.discovered, (long)self.connected);
    fflush(stdout);
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        BtCtl *b = [BtCtl new];
        int sec = argc > 1 ? atoi(argv[1]) : 10;
        if (sec < 2 || sec > 40) sec = 10;
        NSString *mode = argc > 2 ? [NSString stringWithUTF8String:argv[2]] : @"scan";
        [b runForSeconds:sec mode:mode];
    }
    return 0;
}
