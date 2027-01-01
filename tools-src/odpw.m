// Non-interactive OpenDirectory password verifier/resetter/creator for root LaunchDaemon.
// Uses public OpenDirectory.framework APIs via opendirectoryd (no direct dslocal writes, no /dev/tty prompts).
#import <Foundation/Foundation.h>
#import <OpenDirectory/OpenDirectory.h>

static void printErr(NSString *tag, NSError *err) {
    if (!err) {
        printf("%s err=none\n", [tag UTF8String]); fflush(stdout);
    } else {
        printf("%s errdomain=%s code=%ld desc=%s\n",
               [tag UTF8String],
               [[err domain] UTF8String] ?: "?",
               (long)[err code],
               [[[err localizedDescription] stringByReplacingOccurrencesOfString:@"\n" withString:@" "] UTF8String] ?: "?");
        fflush(stdout);
    }
}

static ODRecord *findRec(ODNode *node, NSString *recType, NSString *name) {
    NSError *err = nil;
    ODRecord *r = [node recordWithRecordType:recType name:name attributes:nil error:&err];
    return r;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc < 4) {
            printf("ODPW_USAGE odpw <verify|setpass|create> <user> <password>\n"); fflush(stdout);
            return 2;
        }
        NSString *action = [NSString stringWithUTF8String:argv[1]];
        NSString *user = [NSString stringWithUTF8String:argv[2]];
        NSString *pass = [NSString stringWithUTF8String:argv[3]];
        NSError *err = nil;
        NSString *usersType = @"dsRecTypeStandard:Users";

        ODSession *session = [ODSession defaultSession];
        ODNode *node = [ODNode nodeWithSession:session name:@"/Local/Default" error:&err];
        if (!node) { printErr(@"OD_NODE_FAIL", err); return 3; }

        if ([action isEqualToString:@"verify"]) {
            ODRecord *rec = findRec(node, usersType, user);
            if (!rec) { printErr(@"OD_REC_MISSING", nil); return 4; }
            err = nil;
            BOOL ok = [rec verifyPassword:pass error:&err];
            if (ok) { printf("OD_VERIFY_OK user=%s\n", [user UTF8String]); fflush(stdout); return 0; }
            printErr(@"OD_VERIFY_FAIL", err);
            return 1;
        }

        if ([action isEqualToString:@"setpass"]) {
            ODRecord *rec = findRec(node, usersType, user);
            if (!rec) { printErr(@"OD_REC_MISSING", nil); return 4; }
            err = nil;
            BOOL ok = [rec changePassword:nil toPassword:pass error:&err];
            printf("OD_SETPASS_NIL_RC=%d\n", ok ? 1 : 0); fflush(stdout);
            if (!ok) {
                printErr(@"OD_SETPASS_NIL_ERR", err);
                return 1;
            }
            // verify immediately
            err = nil;
            BOOL vok = [rec verifyPassword:pass error:&err];
            printf("OD_SETPASS_VERIFY=%d\n", vok ? 1 : 0); fflush(stdout);
            if (!vok) printErr(@"OD_SETPASS_VERIFY_ERR", err);
            return vok ? 0 : 5;
        }

        if ([action isEqualToString:@"setpwattr"]) {
            ODRecord *rec = findRec(node, usersType, user);
            if (!rec) { printErr(@"OD_REC_MISSING", nil); return 4; }
            err = nil;
            BOOL ok = [rec setValue:pass forAttribute:@"dsAttrTypeStandard:Password" error:&err];
            printf("OD_SETPW_ATTR_RC=%d\n", ok ? 1 : 0); fflush(stdout);
            if (!ok) printErr(@"OD_SETPW_ATTR_ERR", err);
            err = nil;
            BOOL vok = [rec verifyPassword:pass error:&err];
            printf("OD_SETPW_ATTR_VERIFY=%d\n", vok ? 1 : 0); fflush(stdout);
            return vok ? 0 : 7;
        }

        if ([action isEqualToString:@"create"]) {
            ODRecord *rec = findRec(node, usersType, user);
            if (rec) {
                printf("OD_USER_EXISTS_REUSING\n"); fflush(stdout);
            } else {
                for (int uid = 502; uid < 595; ++uid) {
                    err = nil;
                    NSString *uStr = [NSString stringWithFormat:@"%d", uid];
                    NSDictionary *attrs = @{
                        @"dsAttrTypeStandard:RealName": user,
                        @"dsAttrTypeStandard:UniqueID": uStr,
                        @"dsAttrTypeStandard:Shell": @"/bin/zsh",
                        @"dsAttrTypeStandard:NFSHomeDirectory": [NSString stringWithFormat:@"/Users/%@", user],
                    };
                    rec = [node createRecordWithRecordType:usersType name:user attributes:attrs error:&err];
                    if (rec) {
                        printf("OD_CREATED_UID=%d\n", uid); fflush(stdout);
                        break;
                    }
                    printf("OD_CREATE_TRY_UID=%d FAILED code=%ld\n", uid, err ? (long)[err code] : -1L); fflush(stdout);
                    // Only retry on UID collision; break otherwise
                }
                if (!rec) { printf("OD_CREATE_ALL_UIDS_FAILED\n"); fflush(stdout); return 6; }
            }
            err = nil;
            BOOL ok1 = [rec setValue:pass forAttribute:@"dsAttrTypeStandard:Password" error:&err];
            printf("OD_CREATE_SETPW_ATTR_RC=%d\n", ok1 ? 1 : 0); fflush(stdout);
            if (!ok1) {
                printErr(@"OD_CREATE_SETPW_ATTR_ERR", err);
                err = nil;
                ok1 = [rec changePassword:nil toPassword:pass error:&err];
                printf("OD_CREATE_CHGPASS_RC=%d\n", ok1 ? 1 : 0); fflush(stdout);
                if (!ok1) printErr(@"OD_CREATE_CHGPASS_ERR", err);
            }
            // Ensure user belongs to staff and admin groups
            for (NSString *gn in @[@"staff", @"admin"]) {
                ODRecord *gr = findRec(node, @"dsRecTypeStandard:Groups", gn);
                if (gr) {
                    err = nil;
                    BOOL gm = [gr addMemberRecord:rec error:&err];
                    printf("OD_GROUP_ADD group=%s rc=%d\n", [gn UTF8String], gm ? 1 : 0); fflush(stdout);
                }
            }
            // verify
            err = nil;
            BOOL vok = [rec verifyPassword:pass error:&err];
            printf("OD_CREATE_VERIFY=%d\n", vok ? 1 : 0); fflush(stdout);
            return vok ? 0 : 7;
        }

        printf("ODPW_UNKNOWN_ACTION\n"); fflush(stdout);
        return 2;
    }
}
