#include <arpa/inet.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <string.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
int main(void) {
    int fd=socket(AF_INET,SOCK_STREAM,0);
    struct timeval timeout={.tv_sec=5};
    struct sockaddr_in a={.sin_family=AF_INET,.sin_port=htons(5555)};
    const char token[]="AP6212A actual guest bidirectional payload\n";
    char buf[sizeof(token)];
    if(fd<0 || setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof timeout) ||
       setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof timeout) ||
       inet_pton(AF_INET,"10.0.2.100",&a.sin_addr)!=1 ||
       connect(fd,(struct sockaddr*)&a,sizeof a)) {perror("connect");return 1;}
    if(write(fd,token,sizeof token)!=sizeof token){perror("write");return 2;}
    size_t n=0;
    while(n<sizeof(token)) {
        ssize_t r=read(fd,buf+n,sizeof(token)-n);
        if(r<=0){perror("read");return 3;} n+=r;
    }
    close(fd);
    if(memcmp(buf,token,sizeof(token)))return 4;
    puts("AP6212A_ASSOC payload=bidirectional-match");
    return 0;
}
