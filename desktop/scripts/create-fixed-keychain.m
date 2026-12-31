#import <Foundation/Foundation.h>
#import <Security/Security.h>

// One-time enrollment only. SecurityAgent owns both password fields.
int main(void) {
    @autoreleasepool {
        NSString *path = [NSHomeDirectory() stringByAppendingPathComponent:
            @"Library/Keychains/Coco-Fixed-Signing.keychain-db"];
        if ([[NSFileManager defaultManager] fileExistsAtPath:path]) {
            NSLog(@"Dedicated keychain already exists. No changes made.");
            return EXIT_FAILURE;
        }
        SecKeychainRef keychain = NULL;
        OSStatus status = SecKeychainCreate(path.fileSystemRepresentation,
            /* passwordLength */ 0, /* password */ NULL, /* promptUser */ true,
            /* initialAccess */ NULL, &keychain);
        if (status != errSecSuccess) {
            NSLog(@"Creation failed (%d): %@", (int)status,
                CFBridgingRelease(SecCopyErrorMessageString(status, NULL)));
            return EXIT_FAILURE;
        }
        CFRelease(keychain);
        NSLog(@"Created the dedicated signing keychain.");
    }
    return EXIT_SUCCESS;
}
