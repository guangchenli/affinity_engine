module mac(input [3:0] A, input [3:0] B, input [7:0] C, output [8:0] R);
  assign R = A*B + C;
endmodule
